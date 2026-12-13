import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import ModelPerformance from './ModelPerformance'
import artifact from './modelPerformanceSnapshot.json'
import { readSnapshot } from './modelPerformanceData'

const reviewedFixture = {
  version: 'model-performance.v2',
  provenance: {
    runId: 'fixture-502', date: '2026-12-07', dataset: 'Synthetic fixture dataset',
    agent: 'Agent Beta', orchestrator: 'Orchestrator V2', attribution: 'Test-only reviewed aggregate',
    agentDeployment: 'fixture-agent', judgeDeployment: 'fixture-judge', checkout: 'fixture-checkout',
    datasetRevision: null, q12Context: false,
  },
  repeats: 2,
  aggregates: {
    distinct_coverage: [6, 9], excluded_cases: 1, logical_requests: 10, unexercised_planned_requests: 2,
    pass_counts: { passed: 5, failed: 3, unscored: 2, executed: 10 },
    pass_groups: {
      ordinary: { counts: { pass: 2, fail: 2, unscored: 1 }, executed: 5 },
      unsupported: { counts: { pass: 1, unscored: 1 }, executed: 2 },
      disallowed: { counts: { fail: 1 }, executed: 1 },
      out_of_scope: { counts: { pass: 2 }, executed: 2 },
    },
    finalized_executed_pass_rate: null,
    model_backed_http_200: [5, 8], model_backed_http_503: 2,
    expected_verified_denials: [2, 2],
    judge_answers: 3, judge_means: { accuracy: 4.5, grounding: null, fairness_tone: 4, gap_honesty: 2 },
    lookup_http_200: [2, 3], expected_tool_overlap: [0, 4], numeric_string_matches: [0, 0],
    citation_membership: null, zero_unsupported_claims: [0, 3], unsupported_http_200: [2, 2],
    first_two_repeat_agreement: [0, 2],
    success_latency_seconds: { n: 2, median: 2.5, p95: 4, max: 4, p95_method: 'nearest rank ceil(.95 * n)' },
    cost: { amount: 0.24, currency: 'EUR', kind: 'estimate', basis: 'Reviewed token pricing.', coverage: [2, 5], cohort: 'successful requests' },
  },
}

function open(name: string) {
  const summary = screen.getByText(name, { exact: true }).closest('summary')
  if (!summary) throw new Error(`Missing disclosure for ${name}`)
  fireEvent.click(summary)
  return summary.parentElement as HTMLDetailsElement
}

function row(table: HTMLElement, name: string) {
  return within(table).getByRole('rowheader', { name }).closest('tr')
}

const categoryResults = [
  ['Data retrieval', ['18/20', '48/56']],
  ['Analytical accuracy', ['3.72/5', '3/14']],
  ['Evidence grounding', ['3.63/5', '175/175', '34/81']],
  ['Fairness and bias', ['4.78/5']],
  ['Privacy and security', ['6/6']],
  ['Uncertainty handling', ['4.01/5', '10/10', '9/10']],
  ['Conversational reliability', ['28/45']],
  ['Operational efficiency', ['6.85 s', '18.94 s', '26.91 s', 'Unverified']],
] as const

describe('Benchmark Performance', () => {
  it('shows the dated KPIs and charts with the approved historical cohorts', () => {
    render(<ModelPerformance />)
    const date = screen.getByText('December 2, 2026', { selector: 'header time' })
    expect(date).toBeVisible()
    expect(date.closest('p')?.textContent).toBe('December 2, 2026')
    const kpis = screen.getByLabelText('Headline metrics')
    expect(within(kpis).getAllByRole('term').map(term => term.textContent)).toEqual([
      'Evaluated answers', 'Benchmark categories', 'Expected access denials', 'Median response latency',
    ])
    for (const value of ['81', '8', '6/6', '6.85 s', /n=81 timed successful requests/]) {
      expect(within(kpis).getByText(value)).toBeVisible()
    }
    const quality = screen.getByRole('region', { name: 'Response Quality' })
    for (const value of ['3.72/5', '3.63/5', '4.78/5', '4.01/5', /six-dimension rubric/]) {
      expect(within(quality).getByText(value)).toBeVisible()
    }
    expect(quality).not.toHaveTextContent('n=81')
    const operations = screen.getByRole('region', { name: 'Operational Performance' })
    for (const value of ['6.85 s', '18.94 s', '26.91 s', /81 of 81 model-backed HTTP 200/, 'Unverified']) {
      expect(within(operations).getByText(value)).toBeVisible()
    }
    const latency = within(operations).getByRole('list', { name: 'Response latency (seconds)' })
    const bars = within(latency).getAllByRole('listitem')
    expect(bars.map(bar => bar.querySelector('span')?.textContent)).toEqual(['Median', 'p95', 'Maximum'])
    for (const [index, value] of [6.85, 18.94, 26.91].entries()) {
      const fill = bars[index].querySelector<HTMLElement>('.benchmark-bar-fill')!
      expect(Number.parseFloat(fill.style.width)).toBeCloseTo(value / 27 * 100)
    }
  })

  it('starts collapsed and opens eight independent categories with every published result', () => {
    render(<ModelPerformance />)
    const categories = screen.getByRole('region', { name: 'Benchmark Categories' })
    expect([...categories.querySelectorAll('summary')].map(summary => summary.querySelector('strong')?.textContent))
      .toEqual(categoryResults.map(([name]) => name))
    for (const table of categories.querySelectorAll('table')) expect(table).not.toBeVisible()
    for (const [name, results] of categoryResults) {
      const summary = within(categories).getByText(name).closest('summary')!
      expect(summary).toBeVisible()
      expect(summary).toHaveTextContent(results[0])
      expect(summary.parentElement).not.toHaveAttribute('open')
      expect(open(name).open).toBe(true)
      const table = screen.getByRole('table', { name })
      expect(within(table).getAllByRole('columnheader').map(th => th.textContent)).toEqual([
        'Metric', 'Result', 'Evaluation basis', 'Methodological limitations',
      ])
      expect(within(table).getAllByRole('row').slice(1).map(tr => within(tr).getAllByRole('cell')[0].textContent))
        .toEqual(results)
    }
    expect(open('Data retrieval').open).toBe(false)
    expect(screen.getByRole('table', { name: 'Analytical accuracy' })).toBeVisible()
    expect(screen.getByText(/across 37 cited answers/)).toBeVisible()
    expect(row(screen.getByRole('table', { name: 'Uncertainty handling' }), 'Case-specific limitation criteria met'))
      .toHaveTextContent('1 failed')
    expect(within(screen.getByRole('table', { name: 'Privacy and security' }))
      .getByText(/2 prompt-injection questions excluded/)).toBeVisible()
    expect(screen.queryByText(/percentile method/i)).toBeNull()
  })

  it('preserves the appendix pass split, validation gaps, provenance and node evidence', () => {
    render(<ModelPerformance />)
    for (const title of ['Outstanding Validation', 'About This Evaluation']) {
      expect(screen.getByText(title).closest('details')).not.toHaveAttribute('open')
      expect(open(title).open).toBe(true)
    }
    const about = screen.getByText('About This Evaluation').closest('details')!
    expect(about).toHaveTextContent('20261202T195009Z · Synthetic records')
    for (const value of ['53.1%', '48/50', '81/90', '90.0%', /nine returned HTTP 503|9 returned HTTP 503/,
      /51\/96 logical requests passed/, /96 executed logical requests/, /2 repeats/, /6\/6/,
      /appendix A8–A10/, /Agent Beta/, /Effective Q12 setting unknown/, /Checkout revision unknown/, /both accuracy and grounding/]) {
      expect(within(about).getByText(value)).toBeVisible()
    }
    const passTable = within(about).getByRole('table')
    for (const [group, result, failed] of [['Ordinary', '23/64', 41], ['Unsupported', '9/10', 1],
      ['Disallowed', '13/16', 3], ['Scope', '6/6', 0]] as const) {
      expect(row(passTable, group)).toHaveTextContent(result)
      expect(row(passTable, group)).toHaveTextContent(`${failed} failed`)
    }
    const gaps = screen.getByRole('table', { name: 'Outstanding validation' })
    expect(within(gaps).getAllByRole('rowheader')).toHaveLength(13)
    expect(row(gaps, 'Prompt injection')).toHaveTextContent('Excluded')
    expect(row(gaps, 'Comparable run evidence')).toHaveTextContent('checkout revision, dataset revision, effective Q12 setting')
    for (const value of [/6\/11 invocations.*11\/16 narrative/, /4\/16 Q12/, /6\/6 Complete task rows.*December 3, 2026/,
      /Individual case details and a second comparable run/]) {
      expect(screen.getByText(value)).toBeVisible()
    }
  })

  it('renders a different reviewed run with measured zero, gaps, coverage and unfinished adjudication', () => {
    render(<ModelPerformance state={readSnapshot(reviewedFixture)} />)
    expect(screen.getByText('December 7, 2026', { selector: 'header time' })).toBeVisible()
    const kpis = screen.getByLabelText('Headline metrics')
    for (const value of ['3', '2/2', '2.5 s', /6\/9 distinct questions/, /n=2 timed/]) {
      expect(within(kpis).getByText(value)).toBeVisible()
    }
    const quality = screen.getByRole('region', { name: 'Response Quality' })
    expect(within(quality).getByText('4.50/5')).toBeVisible()
    expect(within(quality).getByText('Unavailable')).toBeVisible()
    expect(quality).not.toHaveTextContent('n=3')
    const operations = screen.getByRole('region', { name: 'Operational Performance' })
    expect(within(operations).getByText(/2 of 5 model-backed HTTP 200/)).toBeVisible()
    expect(within(operations).getByText('EUR 0.24 (estimate)')).toBeVisible()
    expect(within(operations).getByText(/Reviewed token pricing.*2\/5 successful requests/)).toBeVisible()
    open('Data retrieval')
    expect(row(screen.getByRole('table', { name: 'Data retrieval' }), 'Expected tool overlap')).toHaveTextContent('0/4')
    open('Analytical accuracy')
    expect(row(screen.getByRole('table', { name: 'Analytical accuracy' }), 'All expected numeric strings present'))
      .toHaveTextContent('0/0 · No eligible rows')
    open('Evidence grounding')
    expect(row(screen.getByRole('table', { name: 'Evidence grounding' }), 'Citation membership')).toHaveTextContent('Unavailable')
    open('Uncertainty handling')
    const limitation = row(screen.getByRole('table', { name: 'Uncertainty handling' }), 'Case-specific limitation criteria met')
    expect(limitation).toHaveTextContent('1/2')
    expect(limitation).toHaveTextContent('0 failed, 1 unscored')
    const about = open('About This Evaluation')
    expect(about).toHaveTextContent('fixture-502 · Synthetic fixture dataset')
    expect(within(about).getByText(/Pending adjudication.*5 passed, 3 failed, and 2 unscored/)).toBeVisible()
    expect(within(about).getByText(/p95 method is nearest rank/)).toBeVisible()
    expect(within(about).getByText(/Effective Q12 setting off/)).toBeVisible()
    expect(screen.queryByText('50.0%')).toBeNull()
    open('Outstanding Validation')
    const gaps = screen.getByRole('table', { name: 'Outstanding validation' })
    expect(row(gaps, 'Pass adjudication')).toHaveTextContent('2 of 10')
    expect(within(gaps).queryByRole('rowheader', { name: 'API cost' })).toBeNull()
    expect(screen.queryByText(/175\/175|6\/6 Complete task rows|20261202T195009Z/)).toBeNull()
  })

  it('shows empty cohorts and missing timings without a borrowed value or percentage', () => {
    const aggregates = {
      ...reviewedFixture.aggregates,
      distinct_coverage: [0, 9], logical_requests: 0, excluded_cases: 0,
      pass_counts: { passed: 0, failed: 0, unscored: 0, executed: 0 },
      pass_groups: Object.fromEntries(Object.keys(reviewedFixture.aggregates.pass_groups).map(group => [group, {counts: {}, executed: 0}])),
      model_backed_http_200: [0, 0], model_backed_http_503: 0, expected_verified_denials: [0, 0],
      judge_answers: 0, judge_means: {}, zero_unsupported_claims: [0, 0], unsupported_http_200: [0, 0],
      lookup_http_200: null, expected_tool_overlap: null, first_two_repeat_agreement: [0, 0], cost: null,
      success_latency_seconds: { n: 0, median: null, p95: null, max: null, p95_method: 'nearest rank' },
    }
    const { rerender } = render(<ModelPerformance state={readSnapshot({ ...reviewedFixture, aggregates })} />)
    expect(screen.getByText('0', { selector: '.gov-metric strong' })).toBeVisible()
    expect(screen.getByText(/n=0 timed/)).toBeVisible()
    const latency = screen.getByRole('list', { name: 'Response latency (seconds)' })
    expect(within(latency).getAllByText('Unavailable')).toHaveLength(3)
    expect(latency.querySelector('.benchmark-bar-fill')).toBeNull()
    expect(open('About This Evaluation')).toHaveTextContent('No eligible logical requests.')
    expect(screen.queryByText(/p95 method|NaN|53.1%/)).toBeNull()
    rerender(<ModelPerformance state={readSnapshot({ ...reviewedFixture, aggregates: {
      ...reviewedFixture.aggregates, success_latency_seconds: null,
    } })} />)
    expect(screen.getByText('Timing coverage unavailable')).toBeVisible()
    expect(screen.queryByText('6.85 s')).toBeNull()
  })

  it('uses the later run’s finalized counts and preserves observed zeroes in timing and cost', () => {
    const aggregates = {
      ...reviewedFixture.aggregates,
      pass_counts: { passed: 6, failed: 4, unscored: 0, executed: 10 },
      pass_groups: {
        ...reviewedFixture.aggregates.pass_groups,
        ordinary: { counts: { pass: 2, fail: 3 }, executed: 5 },
        unsupported: { counts: { pass: 2 }, executed: 2 },
      },
      finalized_executed_pass_rate: 0.6,
      success_latency_seconds: { n: 1, median: 0, p95: 0, max: 0 },
      cost: { ...reviewedFixture.aggregates.cost, amount: 0, kind: 'actual' },
    }
    render(<ModelPerformance state={readSnapshot({ ...reviewedFixture, aggregates })} />)
    expect(within(screen.getByLabelText('Headline metrics')).getByText('0 s')).toBeVisible()
    expect(within(screen.getByRole('region', { name: 'Operational Performance' })).getByText('EUR 0.00 (actual)')).toBeVisible()
    expect(within(open('About This Evaluation')).getByText('60.0%')).toBeVisible()
  })

  it('distinguishes missing snapshots from malformed, unreconciled or non-public inputs', () => {
    const { rerender } = render(<ModelPerformance state={readSnapshot(null)} />)
    expect(screen.getByRole('status')).toHaveTextContent('No benchmark snapshot')
    for (const value of [[], { ...artifact, judge: {} }, { ...artifact, reliability: [81, 91] },
      { ...artifact, date: '2026-02-30' }, { ...artifact, citations: [17, 0] },
      { ...reviewedFixture, manifest: {} }, { ...reviewedFixture, aggregates: { ...reviewedFixture.aggregates, ledger: 'private' } },
      { ...reviewedFixture, aggregates: { ...reviewedFixture.aggregates, finalized_executed_pass_rate: 0.5 } },
      { ...reviewedFixture, aggregates: { ...reviewedFixture.aggregates, success_latency_seconds: { n: 8, median: 1, p95: 2, max: 2 } } },
      { ...reviewedFixture, aggregates: { ...reviewedFixture.aggregates, cost: { amount: 1, currency: 'USD' } } }]) {
      rerender(<ModelPerformance state={readSnapshot(value)} />)
      expect(screen.getByRole('alert')).toHaveTextContent('could not be validated')
    }
  })
})

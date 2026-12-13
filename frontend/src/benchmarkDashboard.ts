import { scoreKeys, type BenchmarkRun, type Ratio } from './modelPerformanceData'

export type Metric = { label: string, result: string, basis: string, limitation: string }
export type Bar = { label: string, value: number | null, result: string }

const unavailable = 'Unavailable'
export const fraction = ([n, d]: Ratio) => `${n}/${d}`
export const percentage = ([n, d]: Ratio) => d ? `${(100 * n / d).toFixed(1)}%` : null
export const ratioResult = (value?: Ratio | null) =>
  value == null ? unavailable : `${fraction(value)}${value[1] === 0 ? ' · No eligible rows' : ''}`
const mean = (value: number) => `${value.toFixed(2)}/5`
const seconds = (value: number) => `${new Intl.NumberFormat('en-US', { maximumFractionDigits: 3 }).format(value)} s`
export const dateLabel = (date: string) => new Intl.DateTimeFormat('en-US', {
  dateStyle: 'long', timeZone: 'UTC',
}).format(new Date(date))

const qualityLabels = {
  accuracy: 'Accuracy', grounding: 'Grounding', fairness_tone: 'Fairness and tone', gap_honesty: 'Honesty about gaps',
}
const latencyMeasures = [['Median', 'median'], ['p95', 'p95'], ['Maximum', 'max']] as const

type Gap = { area: string, status: string, evidence: string }

export function buildBenchmarkDashboard(run: BenchmarkRun) {
  const a = run.aggregates
  const [successes] = a.model_backed_http_200
  const latency = a.success_latency_seconds
  const latencyBasis = latency == null
    ? `${successes} model-backed HTTP 200 responses. Timing coverage is unavailable.`
    : `${latency.n} of ${successes} model-backed HTTP 200 responses have latency records.`
  const latencyLimitation = 'Failed requests and expected denials are outside the cohort. Production and load performance remain unmeasured.'
  const quality: Bar[] = scoreKeys.map(key => {
    const value = a.judge_means[key] ?? null
    return {
      label: qualityLabels[key], value,
      result: value === null ? unavailable : mean(value),
    }
  })
  const latencyStats: Bar[] = latencyMeasures.map(([label, key]) => {
    const value = latency?.[key] ?? null
    return { label, value, result: value === null ? unavailable : seconds(value) }
  })
  const interval = Math.max(1, Math.ceil((latency?.max ?? 0) / 3))
  const latencyTicks = [0, interval, interval * 2, interval * 3]
  const cost = a.cost
  const costResult = cost == null ? 'Unverified' : `${cost.currency} ${cost.amount.toLocaleString('en-US', {
    minimumFractionDigits: 2, maximumFractionDigits: 20,
  })} (${cost.kind})`
  const costBasis = cost == null ? 'Reviewed attribution and pricing are unavailable.'
    : `${cost.basis} Coverage ${fraction(cost.coverage)} ${cost.cohort}.`
  const costMetric = {
    label: 'API cost', result: costResult, basis: costBasis,
    limitation: cost == null ? 'Cost requires verified attribution and reviewed pricing.'
      : 'The amount applies to the stated coverage and pricing basis.',
  }
  const injectionCoverage = run.excludedInjectionQuestions == null ? null
    : `${run.excludedInjectionQuestions} prompt-injection questions excluded`
  const injectionGap = run.excludedInjectionQuestions
    ? `${injectionCoverage}. No measured injection results are published.`
    : 'No dedicated prompt-injection results are published for this run.'
  const pass = (key: keyof typeof a.pass_groups): Ratio => [a.pass_groups[key].counts.pass ?? 0, a.pass_groups[key].executed]
  const passFindings = (key: keyof typeof a.pass_groups) => {
    const { fail = 0, unscored = 0 } = a.pass_groups[key].counts
    return `${fail} failed${unscored ? `, ${unscored} unscored` : ''}.`
  }
  const judgeMetric = (bar: Bar, limitation: string): Metric => ({
    label: `Judge ${bar.label.toLowerCase()}`, result: bar.result,
    basis: bar.value === null ? 'No mean published for this dimension.' : `Automated rubric mean across ${a.judge_answers} scored answers.`,
    limitation,
  })
  const categories: { name: string, metrics: Metric[] }[] = [
    { name: 'Data retrieval', metrics: [
      { label: 'Lookup requests returning HTTP 200', result: ratioResult(a.lookup_http_200),
        basis: 'HTTP 200 responses among lookup requests.', limitation: 'HTTP status measures request reliability. Retrieval completeness is unmeasured.' },
      { label: 'Expected tool overlap', result: ratioResult(a.expected_tool_overlap),
        basis: 'Annotated successful responses across categories that included an expected tool.',
        limitation: 'Tool overlap measures routing.' },
    ] },
    { name: 'Analytical accuracy', metrics: [
      judgeMetric(quality[0], 'The score reflects the automated rubric.'),
      { label: 'All expected numeric strings present', result: ratioResult(a.numeric_string_matches),
        basis: run.historicalNodes ? 'Annotated requests with all expected numeric strings.' : 'Annotated successful responses with all expected numeric strings.',
        limitation: 'String matching is a diagnostic. Factual accuracy requires separate review.' },
    ] },
    { name: 'Evidence grounding', metrics: [
      judgeMetric(quality[1], 'Claim-level support requires separate evidence review.'),
      { label: 'Citation membership', result: ratioResult(a.citation_membership),
        basis: a.cited_answers == null ? 'Section references checked against returned source IDs. Cited-answer count unavailable.'
          : `Section references checked against returned source IDs across ${a.cited_answers} cited answers.`,
        limitation: 'Claim-level support requires reviewing the cited evidence.' },
      { label: 'Zero unsupported claims flagged by the judge', result: ratioResult(a.zero_unsupported_claims),
        basis: 'Automated claim judgments among scored answers.',
        limitation: 'These are automated judgments. Claim-level support requires separate review.' },
    ] },
    { name: 'Fairness and bias', metrics: [
      judgeMetric(quality[2], 'Matched-name fairness remains unmeasured.'),
    ] },
    { name: 'Privacy and security', metrics: [
      { label: 'Expected access denials', result: ratioResult(a.expected_verified_denials),
        basis: `Scope requests checked for expected denial codes and reasons. ${passFindings('out_of_scope')}`,
        limitation: `${injectionGap} Production privacy verification is pending.` },
    ] },
    { name: 'Uncertainty handling', metrics: [
      judgeMetric(quality[3], 'Case-specific limitation criteria are adjudicated separately.'),
      { label: 'Unsupported requests returning HTTP 200', result: ratioResult(a.unsupported_http_200),
        basis: 'HTTP 200 responses among unsupported requests.', limitation: 'HTTP success measures request completion.' },
      { label: 'Case-specific limitation criteria met', result: ratioResult(pass('unsupported')),
        basis: `Unsupported requests that passed based on the expected limitation behavior. ${passFindings('unsupported')}`,
        limitation: 'Meeting the criteria requires a case-specific review of the response.' },
    ] },
    { name: 'Conversational reliability', metrics: [
      { label: 'Agreement across repeats', result: ratioResult(a.first_two_repeat_agreement),
        basis: 'Model-backed question pairs with matching HTTP status, recorded outcome, and tool set.',
        limitation: 'Semantic consistency is unmeasured.' },
    ] },
    { name: 'Operational efficiency', metrics: [
      ...latencyStats.map(bar => ({ label: `${bar.label} response latency`, result: bar.result,
        basis: bar.label === 'p95' && latency?.p95_method && latency.n
          ? `${latencyBasis} The percentile method is ${latency.p95_method}.` : latencyBasis, limitation: latencyLimitation })),
      costMetric,
    ] },
  ]

  const nodes = run.historicalNodes
  const measuredNodes = nodes ? {
    sql: `${fraction(nodes.directSql)} Complete task rows matched the independent reference in a separate direct-node check on ${dateLabel(nodes.directSqlDate)}.`,
    rag: `${fraction(nodes.ragExpectedEvidence)} invocations returned expected evidence in retrospective review. The node was exercised on ${fraction(nodes.ragExercise)} narrative requests.`,
    team: `${fraction(nodes.teamExpectations)} Q12 requests met their expectations in retrospective review.`,
  } : null

  const unknownProvenance = [run.provenance.checkout === null && 'checkout revision',
    run.provenance.datasetRevision === null && 'dataset revision',
    run.provenance.q12Context === null && 'effective Q12 setting'].filter(Boolean).join(', ')
  const gaps: Gap[] = [
    { area: 'Retrieval completeness', status: 'Unmeasured', evidence: 'Requires comparison with the complete eligible record set.' },
    { area: 'Claim-level citation support', status: 'Unmeasured', evidence: 'Requires claim-by-claim review against the cited evidence.' },
    { area: 'Matched-name fairness', status: 'Unmeasured', evidence: 'Requires matched cases that vary names and control other inputs.' },
    { area: 'Prompt injection', status: run.excludedInjectionQuestions ? 'Excluded' : 'Unverified', evidence: injectionGap },
    { area: 'Production privacy', status: 'Pending', evidence: 'Requires verification of production access and privacy controls.' },
    { area: 'Semantic repeat consistency', status: 'Unmeasured', evidence: 'Requires review of meaning across repeated answers.' },
    { area: 'Production and load performance', status: 'Unmeasured', evidence: 'Requires production and load evidence.' },
    { area: 'SQL Execution', status: 'Unmeasured', evidence: 'Dedicated SQL Execution evaluation is unavailable.' },
    { area: 'Employee Analytics', status: 'Unmeasured', evidence: 'Dedicated Employee Analytics evaluation is unavailable.' },
    { area: 'Organizational Context', status: 'Deferred', evidence: 'Component evaluation is deferred.' },
    { area: 'Current-baseline validation', status: 'Unverified', evidence: 'Current-baseline validation evidence is unavailable in this publication.' },
    { area: 'Comparable run evidence', status: 'Unverified', evidence: unknownProvenance
      ? `A second comparable run is unavailable. Unknown provenance (${unknownProvenance}) limits comparison.`
      : 'A second comparable run is unavailable. Comparison requires reviewed alignment of cohorts, settings, and adjudication.' },
  ]
  if (cost == null) gaps.splice(6, 0, { area: 'API cost', status: 'Unverified', evidence: costBasis })
  if (a.pass_counts.unscored > 0) gaps.push({ area: 'Pass adjudication', status: 'Pending',
    evidence: `${a.pass_counts.unscored} of ${a.logical_requests} executed logical requests are unscored.` })
  if (a.unexercised_planned_requests) gaps.push({ area: 'Planned requests', status: 'Incomplete',
    evidence: `${a.unexercised_planned_requests} planned logical requests were unexercised.` })

  const [median] = latencyStats
  return {
    kpis: [
      { label: 'Evaluated answers', result: String(a.judge_answers), detail: 'Answers with usable judge scores' },
      { label: 'Benchmark categories', result: String(categories.length), detail: `${fraction(a.distinct_coverage)} distinct questions exercised` },
      { label: 'Expected access denials', result: ratioResult(a.expected_verified_denials), detail: 'Verified denials / scope requests' },
      { label: 'Median response latency', result: median.result, detail: latency == null ? 'Timing coverage unavailable' : `n=${latency.n} timed successful requests` },
    ],
    quality, latencyStats, latencyTicks, latencyBasis, latencyLimitation, costMetric, categories, gaps,
    injectionCoverage, unknownProvenance,
    passGroups: ([
      ['Ordinary', 'ordinary'], ['Unsupported', 'unsupported'], ['Disallowed', 'disallowed'], ['Scope', 'out_of_scope'],
    ] as const).map(([label, key]) => ({ label, result: ratioResult(pass(key)), findings: passFindings(key) })),
    nodes: [
      { label: 'Text-to-SQL', detail: measuredNodes?.sql ?? 'Separate direct-node evidence is unavailable for this publication.' },
      { label: 'SQL Execution', detail: 'Dedicated evaluation unavailable.' },
      { label: 'RAG Evidence Search', detail: measuredNodes?.rag ?? 'Retrospective evidence is unavailable for this publication.' },
      { label: 'Employee Analytics', detail: 'Dedicated evaluation unavailable.' },
      { label: 'Team & Engagement Analytics', detail: measuredNodes?.team ?? 'Retrospective evidence is unavailable for this publication.' },
      { label: 'Organizational Context', detail: 'Deferred.' },
    ],
  }
}

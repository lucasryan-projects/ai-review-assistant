export type Ratio = [number, number]
const groupKeys = ['ordinary', 'unsupported', 'disallowed', 'out_of_scope'] as const
export const scoreKeys = ['accuracy', 'grounding', 'fairness_tone', 'gap_honesty'] as const
type Group = typeof groupKeys[number]
type Score = typeof scoreKeys[number]
const diagnosticKeys = [
  'lookup_http_200', 'expected_tool_overlap', 'numeric_string_matches', 'citation_membership',
  'zero_unsupported_claims', 'unsupported_http_200', 'first_two_repeat_agreement',
] as const

type PassCounts = { passed: number, failed: number, unscored: number, executed: number }
type GroupCounts = { counts: { pass?: number, fail?: number, unscored?: number }, executed: number }
type Latency = { n: number, median: number | null, p95: number | null, max: number | null, p95_method?: string | null }
type Cost = { amount: number, currency: string, kind: 'actual' | 'estimate', basis: string, coverage: Ratio, cohort: string }
type NodeEvidence = { directSqlDate: string, directSql: Ratio, ragExercise: Ratio, ragExpectedEvidence: Ratio, teamExpectations: Ratio }

type Provenance = {
  runId: string, date: string, dataset: string, agent: string, orchestrator: string,
  agentDeployment: string | null, judgeDeployment: string | null, attribution: string,
  checkout: string | null, datasetRevision: string | null, q12Context: boolean | null,
}
type RunAggregates = Partial<Record<typeof diagnosticKeys[number], Ratio | null>> & {
  distinct_coverage: Ratio
  excluded_cases: number
  logical_requests: number
  unexercised_planned_requests?: number
  pass_counts: PassCounts
  pass_groups: Record<Group, GroupCounts>
  finalized_executed_pass_rate: number | null
  model_backed_http_200: Ratio
  model_backed_http_503: number
  expected_verified_denials: Ratio
  judge_answers: number
  judge_means: Partial<Record<Score, number | null>>
  cited_answers?: number | null
  success_latency_seconds?: Latency | null
  cost?: Cost | null
}
type ReviewedRun = {
  version: 'model-performance.v2'
  provenance: Provenance
  repeats: number
  excludedInjectionQuestions?: number | null
  aggregates: RunAggregates
}
export type BenchmarkRun = Omit<ReviewedRun, 'version'> & { historicalNodes?: NodeEvidence }
type SnapshotState = { status: 'ready', run: BenchmarkRun } | { status: 'missing' | 'invalid' }

const object = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const onlyKeys = (value: Record<string, unknown>, keys: readonly string[]) =>
  Object.keys(value).every(key => keys.includes(key))
const count = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
const positive = (value: unknown): value is number => count(value) && value > 0
const nonnegative = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value >= 0
const ratio = (value: unknown): value is Ratio =>
  Array.isArray(value) && value.length === 2 && count(value[0]) && count(value[1]) && value[0] <= value[1]
const label = (value: unknown): value is string => typeof value === 'string' && value.trim().length > 0
const score = (value: unknown): value is number => typeof value === 'number' && value >= 1 && value <= 5
const isDate = (value: unknown) => {
  if (!label(value)) return false
  const parsed = new Date(value)
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value
}

const provenanceLabels = ['runId', 'date', 'dataset', 'agent', 'orchestrator', 'attribution'] as const
const revisions = ['checkout', 'datasetRevision'] as const
const deploymentKeys = ['agentDeployment', 'judgeDeployment'] as const
const passCountKeys = ['passed', 'failed', 'unscored', 'executed'] as const
const requiredRatios = ['distinct_coverage', 'model_backed_http_200', 'expected_verified_denials'] as const
const requiredCounts = ['excluded_cases', 'logical_requests', 'model_backed_http_503', 'judge_answers'] as const

function validLatency(value: unknown, successes: number) {
  if (value == null) return true
  if (!object(value) || !onlyKeys(value, ['n', 'median', 'p95', 'max', 'p95_method']) ||
      !count(value.n) || value.n > successes || !(value.p95_method == null || label(value.p95_method))) return false
  const { n, median, p95, max } = value
  if (n === 0) return median === null && p95 === null && max === null
  return nonnegative(median) && nonnegative(p95) && nonnegative(max) && median <= p95 && p95 <= max
}

function validCost(value: unknown) {
  if (value == null) return true
  return object(value) && onlyKeys(value, ['amount', 'currency', 'kind', 'basis', 'coverage', 'cohort']) &&
    nonnegative(value.amount) && label(value.currency) && /^[A-Z]{3}$/.test(value.currency) &&
    (value.kind === 'actual' || value.kind === 'estimate') && label(value.basis) &&
    ratio(value.coverage) && value.coverage[0] > 0 && label(value.cohort)
}

function validGroup(value: unknown) {
  if (!object(value) || !onlyKeys(value, ['counts', 'executed']) || !count(value.executed) ||
      !object(value.counts) || !onlyKeys(value.counts, ['pass', 'fail', 'unscored'])) return false
  const { pass = 0, fail = 0, unscored = 0 } = value.counts
  return count(pass) && count(fail) && count(unscored) && pass + fail + unscored === value.executed
}

function validAggregates(value: unknown): value is RunAggregates {
  if (!object(value) || !onlyKeys(value, [...diagnosticKeys, ...requiredRatios, ...requiredCounts,
    'pass_counts', 'pass_groups', 'finalized_executed_pass_rate', 'judge_means', 'cited_answers',
    'success_latency_seconds', 'cost', 'unexercised_planned_requests']) ||
    !requiredRatios.every(key => ratio(value[key])) || !requiredCounts.every(key => count(value[key])) ||
    !diagnosticKeys.every(key => value[key] == null || ratio(value[key])) ||
    !(value.cited_answers == null || count(value.cited_answers)) ||
    !(value.unexercised_planned_requests === undefined || count(value.unexercised_planned_requests))) return false

  const { pass_counts, pass_groups, judge_means } = value
  if (!object(pass_counts) || !onlyKeys(pass_counts, passCountKeys) ||
      !passCountKeys.every(key => count(pass_counts[key])) ||
      !object(pass_groups) || !onlyKeys(pass_groups, groupKeys) || !groupKeys.every(key => validGroup(pass_groups[key])) ||
      !object(judge_means) || !onlyKeys(judge_means, scoreKeys) ||
      !scoreKeys.every(key => judge_means[key] == null || (value.judge_answers !== 0 && score(judge_means[key])))) return false

  const a = value as RunAggregates
  const [questions, corpus] = a.distinct_coverage
  const [successes, backed] = a.model_backed_http_200
  const [denials, scope] = a.expected_verified_denials
  const { passed, failed, unscored, executed } = a.pass_counts
  const sums = groupKeys.reduce((total, group) => {
    const counts = a.pass_groups[group].counts
    return { passed: total.passed + (counts.pass ?? 0), failed: total.failed + (counts.fail ?? 0),
      unscored: total.unscored + (counts.unscored ?? 0) }
  }, { passed: 0, failed: 0, unscored: 0 })
  const expectedRate = executed > 0 && unscored === 0 ? passed / executed : null
  return questions + a.excluded_cases <= corpus && questions <= executed &&
    passed === sums.passed && failed === sums.failed && unscored === sums.unscored &&
    executed === passed + failed + unscored && executed === a.logical_requests &&
    executed === backed + scope && denials === (a.pass_groups.out_of_scope.counts.pass ?? 0) &&
    scope === a.pass_groups.out_of_scope.executed &&
    successes + a.model_backed_http_503 <= backed && a.judge_answers <= successes &&
    (a.cited_answers ?? 0) <= successes &&
    (a.zero_unsupported_claims == null || a.zero_unsupported_claims[1] === a.judge_answers) &&
    (a.unsupported_http_200 == null || a.unsupported_http_200[1] === a.pass_groups.unsupported.executed) &&
    a.finalized_executed_pass_rate === expectedRate &&
    validLatency(a.success_latency_seconds, successes) && validCost(a.cost)
}

function readReviewed(value: Record<string, unknown>): BenchmarkRun | undefined {
  const { provenance, repeats, excludedInjectionQuestions, aggregates } = value
  if (!onlyKeys(value, ['version', 'provenance', 'repeats', 'excludedInjectionQuestions', 'aggregates']) ||
      !object(provenance) || !onlyKeys(provenance, [...provenanceLabels, ...revisions, ...deploymentKeys, 'q12Context']) ||
      !provenanceLabels.every(key => label(provenance[key])) || !isDate(provenance.date) ||
      ![...revisions, ...deploymentKeys].every(key => provenance[key] === null || label(provenance[key])) ||
      !(provenance.q12Context === null || typeof provenance.q12Context === 'boolean') ||
      !positive(repeats) || !validAggregates(aggregates) ||
      aggregates.logical_requests > aggregates.distinct_coverage[0] * repeats ||
      !(excludedInjectionQuestions == null || (count(excludedInjectionQuestions) &&
        excludedInjectionQuestions <= aggregates.excluded_cases))) return
  const run = value as ReviewedRun
  return { provenance: run.provenance, repeats, excludedInjectionQuestions: run.excludedInjectionQuestions, aggregates }
}

// v1 is the appendix format. Its cohort and missing-provenance conventions stay here.
const legacyRatios = [
  'coverage', 'reliability', 'citations', 'lookupHttp200', 'toolOverlap', 'numericMatches',
  'repeatAgreement', 'ragExercise', 'ragExpectedEvidence', 'teamExpectations', 'directSql',
  'unsupportedHttp200', 'judgeNoUnsupportedClaims',
] as const
const legacyGroups = ['ordinary', 'unsupported', 'disallowed', 'scope'] as const
const legacyScores = ['accuracy', 'grounding', 'fairnessTone', 'gapHonesty'] as const
const legacyLabels = [...provenanceLabels, ...deploymentKeys, 'directSqlDate'] as const
type LegacySnapshot = Record<typeof legacyRatios[number], Ratio> & Record<typeof legacyLabels[number], string> & {
  checkout: string | null, datasetRevision: string | null
  passes: Record<typeof legacyGroups[number], Ratio>
  repeats: number, excluded: number, http503: number, citedAnswers: number
  judge: Record<typeof legacyScores[number], number> & { answers: number }
  latencySeconds: { median: number, p95: number, max: number }
}
function readLegacy(value: Record<string, unknown>): BenchmarkRun | undefined {
  const { judge, passes, latencySeconds } = value
  if (!onlyKeys(value, ['version', ...legacyRatios, ...legacyLabels, ...revisions,
      'passes', 'repeats', 'excluded', 'http503', 'citedAnswers', 'judge', 'latencySeconds']) ||
      !legacyLabels.every(key => label(value[key])) ||
      !legacyRatios.every(key => ratio(value[key]) && value[key][1] > 0) ||
      !revisions.every(key => value[key] === null || label(value[key])) ||
      !positive(value.repeats) || !count(value.excluded) || !count(value.http503) || !count(value.citedAnswers) ||
      !object(passes) || !onlyKeys(passes, legacyGroups) ||
      !legacyGroups.every(key => ratio(passes[key]) && passes[key][1] > 0) ||
      !object(judge) || !onlyKeys(judge, ['answers', ...legacyScores]) || !positive(judge.answers) ||
      !legacyScores.every(key => score(judge[key])) ||
      !object(latencySeconds) || !onlyKeys(latencySeconds, ['median', 'p95', 'max']) ||
      !['median', 'p95', 'max'].every(key => nonnegative(latencySeconds[key])) ||
      !isDate(value.date) || !isDate(value.directSqlDate)) return

  const s = value as LegacySnapshot
  const [passed, executed] = legacyGroups.reduce<Ratio>(([p, e], key) => [
    p + s.passes[key][0], e + s.passes[key][1],
  ], [0, 0])
  const group = ([pass, executed]: Ratio) => ({ counts: { pass, fail: executed - pass }, executed })
  const aggregates: RunAggregates = {
    distinct_coverage: s.coverage, excluded_cases: s.excluded, logical_requests: executed,
    pass_counts: { passed, failed: executed - passed, unscored: 0, executed },
    pass_groups: { ordinary: group(s.passes.ordinary), unsupported: group(s.passes.unsupported),
      disallowed: group(s.passes.disallowed), out_of_scope: group(s.passes.scope) },
    finalized_executed_pass_rate: passed / executed,
    model_backed_http_200: s.reliability, model_backed_http_503: s.http503,
    expected_verified_denials: s.passes.scope, judge_answers: s.judge.answers,
    judge_means: { accuracy: s.judge.accuracy, grounding: s.judge.grounding,
      fairness_tone: s.judge.fairnessTone, gap_honesty: s.judge.gapHonesty },
    citation_membership: s.citations, cited_answers: s.citedAnswers,
    lookup_http_200: s.lookupHttp200, expected_tool_overlap: s.toolOverlap, numeric_string_matches: s.numericMatches,
    unsupported_http_200: s.unsupportedHttp200, zero_unsupported_claims: s.judgeNoUnsupportedClaims,
    first_two_repeat_agreement: s.repeatAgreement,
    success_latency_seconds: { ...s.latencySeconds, n: s.reliability[0] },
  }
  if (!validAggregates(aggregates) || !/^\d{8}T\d{6}Z$/.test(s.runId) ||
      executed !== s.coverage[0] * s.repeats || s.coverage[0] + s.excluded !== s.coverage[1] ||
      s.reliability[0] + s.http503 !== s.reliability[1] || s.ragExercise[0] !== s.ragExpectedEvidence[1]) return
  const { runId, date, dataset, agent, orchestrator, agentDeployment, judgeDeployment, attribution, checkout,
    datasetRevision, directSqlDate, directSql, ragExercise, ragExpectedEvidence, teamExpectations } = s
  return {
    provenance: { runId, date, dataset, agent, orchestrator, agentDeployment, judgeDeployment, attribution,
      checkout, datasetRevision, q12Context: null },
    repeats: s.repeats, excludedInjectionQuestions: s.excluded, aggregates,
    historicalNodes: { directSqlDate, directSql, ragExercise, ragExpectedEvidence, teamExpectations },
  }
}

export function readSnapshot(value: unknown): SnapshotState {
  if (value == null) return { status: 'missing' }
  if (!object(value)) return { status: 'invalid' }
  const run = value.version === 'model-performance.v1' ? readLegacy(value)
    : value.version === 'model-performance.v2' ? readReviewed(value) : undefined
  return run ? { status: 'ready', run } : { status: 'invalid' }
}

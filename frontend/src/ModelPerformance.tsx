import type { ReactNode } from 'react'
import { buildBenchmarkDashboard, dateLabel, fraction, percentage, ratioResult, type Bar, type Metric } from './benchmarkDashboard'
import { readSnapshot, type BenchmarkRun } from './modelPerformanceData'
import artifact from './modelPerformanceSnapshot.json'

const publishedSnapshot = readSnapshot(artifact)
type Dashboard = ReturnType<typeof buildBenchmarkDashboard>
let preparedDashboard: Dashboard | undefined

export function warmBenchmarkDashboard() {
  if (publishedSnapshot.status !== 'ready') return false
  preparedDashboard ??= buildBenchmarkDashboard(publishedSnapshot.run)
  return true
}

function BenchmarkBars({ bars, ticks, axis }: { bars: Bar[], ticks: number[], axis: string }) {
  const max = ticks[ticks.length - 1]
  return <>
    <ul className="benchmark-bars" aria-label={axis}>
      {bars.map(bar => <li key={bar.label}>
        <div className="benchmark-bar-label">
          <span>{bar.label}</span>
          <strong>{bar.result}</strong>
        </div>
        <div className="benchmark-bar-track" aria-hidden="true">
          {bar.value != null && <div className="benchmark-bar-fill" style={{ width: `${bar.value / max * 100}%` }} />}
        </div>
      </li>)}
    </ul>
    <div className="benchmark-axis" aria-hidden="true">{ticks.map(tick => <span key={tick}>{tick}</span>)}</div>
    <p className="benchmark-axis-label">{axis}</p>
  </>
}

function MetricTable({ name, metrics }: { name: string, metrics: Metric[] }) {
  return <table className="benchmark-table" aria-label={name}>
    <thead><tr><th scope="col">Metric</th><th scope="col">Result</th><th scope="col">Evaluation basis</th>
      <th scope="col">Methodological limitations</th></tr></thead>
    <tbody>{metrics.map(metric => <tr key={metric.label}>
      <th scope="row">{metric.label}</th><td className="benchmark-result">{metric.result}</td>
      <td>{metric.basis}</td><td>{metric.limitation}</td>
    </tr>)}</tbody>
  </table>
}

function BenchmarkDisclosure({ title, children }: { title: string, children: ReactNode }) {
  return <details className="gov-panel benchmark-disclosure">
    <summary>{title}</summary>
    <div className="benchmark-disclosure-body">{children}</div>
  </details>
}

function AboutEvaluation({ run, dashboard }: { run: BenchmarkRun, dashboard: Dashboard }) {
  const { provenance: p, aggregates: a } = run
  const { passed, executed, failed, unscored } = a.pass_counts
  const q12 = p.q12Context === null ? 'unknown' : p.q12Context ? 'on' : 'off'
  const overall = a.finalized_executed_pass_rate === null ? null : percentage([passed, executed])
  return <BenchmarkDisclosure title="About This Evaluation">
    <h4>Run provenance</h4>
    <p>{p.attribution}. {dateLabel(p.date)} · <code>{p.runId}</code> · {p.dataset}.</p>
    <p>{p.agent} · {p.orchestrator}. Reported Azure deployments were {p.agentDeployment ?? 'unknown'} for the agent
      and {p.judgeDeployment ?? 'unknown'} for the separate judge.</p>
    <p>Checkout revision {p.checkout ?? 'unknown'}. Dataset revision {p.datasetRevision ?? 'unknown'}.
      Effective Q12 setting {q12}.{dashboard.unknownProvenance && ' Missing provenance limits comparison with another run.'}</p>
    <h4>Coverage and reliability</h4>
    <p><strong>{fraction(a.distinct_coverage)}</strong> distinct questions exercised · {run.repeats} repeats planned per selected question ·
      {' '}{a.logical_requests} executed logical requests. {a.excluded_cases} questions were excluded
      {dashboard.injectionCoverage && ` (${dashboard.injectionCoverage})`}.
      Excluded questions stay in the coverage denominator and are outside the pass denominator.</p>
    {Boolean(a.unexercised_planned_requests) && <p>{a.unexercised_planned_requests} planned logical requests were unexercised.</p>}
    <p><strong>{ratioResult(a.model_backed_http_200)}</strong> model-backed requests returned HTTP 200
      {percentage(a.model_backed_http_200) && <> (<strong>{percentage(a.model_backed_http_200)}</strong>)</>}.
      {' '}{a.model_backed_http_503} returned HTTP 503. Expected denials are accounted for separately.</p>
    <h4>Mixed-rule pass rate</h4>
    <p>{overall !== null ? <><strong>{overall}</strong> ({fraction([passed, executed])} logical requests passed).</>
      : executed === 0 ? 'No eligible logical requests.'
        : <>Pending adjudication. {passed} passed, {failed} failed, and {unscored} unscored across {executed} executed logical requests.</>}</p>
    <p>Each executed repeat counts once. Ordinary cases require at least 4/5 on both accuracy and grounding.
      Unsupported and disallowed cases use case-specific limitation and refusal criteria. Scope cases require the expected
      denial. Unexpected request errors count as failures.</p>
    <table className="benchmark-table" aria-label="Pass adjudication by request group">
      <thead><tr><th scope="col">Request group</th><th scope="col">Passed / executed</th><th scope="col">Findings</th></tr></thead>
      <tbody>{dashboard.passGroups.map(group => <tr key={group.label}>
        <th scope="row">{group.label}</th><td className="benchmark-result">{group.result}</td><td>{group.findings}</td>
      </tr>)}</tbody>
    </table>
    <h4>Judging, citations, and timing</h4>
    <p>The automated judge used a six-dimension rubric. {a.judge_answers} of {a.model_backed_http_200[0]} HTTP 200 responses had usable judge scores.
      Citation membership checks whether section references match returned source IDs. Claim-level support requires separate evidence review.</p>
    <p>{dashboard.latencyBasis} {dashboard.latencyLimitation}
      {Boolean(a.success_latency_seconds?.n && a.success_latency_seconds.p95_method) &&
        <> The p95 method is {a.success_latency_seconds?.p95_method}.</>}</p>
  </BenchmarkDisclosure>
}

export default function ModelPerformance({ state = publishedSnapshot } = {}) {
  if (state.status !== 'ready') {
    return <section className="gov-panel"><h3>Benchmark Performance</h3>
      <p className="gov-empty" role={state.status === 'invalid' ? 'alert' : 'status'}>
        {state.status === 'invalid' ? 'The benchmark snapshot could not be validated.' : 'No benchmark snapshot is available.'}
      </p>
    </section>
  }
  const run = state.run
  const dashboard = (state === publishedSnapshot ? preparedDashboard : undefined) ?? buildBenchmarkDashboard(run)
  const p = run.provenance
  return <>
    <section className="benchmark-dashboard" aria-labelledby="benchmark-title">
      <header className="benchmark-heading">
        <h3 id="benchmark-title">Benchmark Performance</h3>
        <p><time dateTime={p.date}>{dateLabel(p.date)}</time></p>
      </header>

      <dl className="gov-metrics benchmark-kpis" aria-label="Headline metrics">
        {dashboard.kpis.map(({ label, result, detail }) => <div className="gov-metric" key={label}>
          <dt>{label}</dt><dd><strong>{result}</strong><small>{detail}</small></dd>
        </div>)}
      </dl>

      <div className="benchmark-charts">
        <section className="gov-panel benchmark-chart" aria-labelledby="response-quality">
          <h4 id="response-quality">Response Quality</h4>
          <p>Four means from the automated judge’s six-dimension rubric.</p>
          <BenchmarkBars bars={dashboard.quality} ticks={[0, 1, 2, 3, 4, 5]} axis="Score out of 5 · Rubric ranges from 1 to 5" />
        </section>
        <section className="gov-panel benchmark-chart" aria-labelledby="operational-performance">
          <h4 id="operational-performance">Operational Performance</h4>
          <p>{dashboard.latencyBasis}</p>
          <BenchmarkBars bars={dashboard.latencyStats} ticks={dashboard.latencyTicks} axis="Response latency (seconds)" />
          <div className="benchmark-cost">
            <div><strong>{dashboard.costMetric.label}</strong><span>{dashboard.costMetric.result}</span></div>
            <p>{dashboard.costMetric.basis}</p>
          </div>
        </section>
      </div>

      <section className="gov-panel benchmark-categories" aria-labelledby="benchmark-categories">
        <h4 id="benchmark-categories">Benchmark Categories</h4>
        <div className="benchmark-category-grid">
          {dashboard.categories.map(({ name, metrics }) => <details className="benchmark-category" key={name}>
            <summary>
              <span><strong>{name}</strong><small>{metrics[0].label}</small></span>
              <span className="benchmark-category-value">{metrics[0].result}</span>
            </summary>
            <MetricTable name={name} metrics={metrics} />
          </details>)}
        </div>
      </section>

      <BenchmarkDisclosure title="Outstanding Validation">
        <table className="benchmark-table" aria-label="Outstanding validation">
          <thead><tr><th scope="col">Area</th><th scope="col">Status</th><th scope="col">Evidence gap</th></tr></thead>
          <tbody>{dashboard.gaps.map(gap => <tr key={gap.area}>
            <th scope="row">{gap.area}</th><td className="benchmark-result">{gap.status}</td><td>{gap.evidence}</td>
          </tr>)}</tbody>
        </table>
      </BenchmarkDisclosure>
      <AboutEvaluation run={run} dashboard={dashboard} />
    </section>

    <section className="gov-panel"><h3>Node-Level Evaluation</h3>
      <div className="gov-nodes">{dashboard.nodes.map(({ label, detail }) =>
        <div key={label}><strong>{label}</strong><small>{detail}</small></div>)}</div>
    </section>
    <section className="gov-panel"><h3>Benchmark Explorer</h3>
      <p className="gov-empty">Individual case details and a second comparable run are unavailable.</p>
    </section>
  </>
}

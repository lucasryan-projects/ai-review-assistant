"""Manager workspace operations shared by HTTP and preparation."""
from statistics import fmean

from ..services.access import require_manager
from ..workspace_models import EngagementBundle, EngagementCategory, EngagementCompanyComparison, EngagementDistribution, EngagementItem, EngagementResult, EngagementSurvey


# Membership and order are shared with the chart through the response metadata.
ENGAGEMENT_CATEGORIES = (
    ('basic_needs', 'Basic Needs', ('Q01', 'Q02')),
    ('individual', 'Individual', ('Q03', 'Q04', 'Q05', 'Q06')),
    ('teamwork', 'Teamwork', ('Q07', 'Q08', 'Q09', 'Q10')),
    ('growth', 'Growth', ('Q11', 'Q12')),
)


def response_distribution(item: EngagementItem) -> EngagementDistribution:
    """Recorded 1–5 counts / item total; never infer missing counts or pool waves."""
    counts = [getattr(item, f'score_{score}_count') for score in range(1, 6)]
    if item.response_count is None or any(count is None for count in counts):
        return EngagementDistribution(status='incomplete')
    if item.response_count < 0 or any(count < 0 for count in counts) or sum(counts) != item.response_count:
        return EngagementDistribution(status='inconsistent')
    if item.response_count == 0:
        return EngagementDistribution(status='empty')
    return EngagementDistribution(status='available',
        percentages=[count / item.response_count * 100 for count in counts])


def company_comparison(mean: float | None, company_mean: float | None, included_count: int) -> EngagementCompanyComparison:
    return EngagementCompanyComparison(mean_score=company_mean, included_mean_count=included_count,
        difference_pct=(mean - company_mean) / company_mean * 100
        if mean is not None and company_mean is not None and company_mean != 0 else None)


def preceding_survey(current: EngagementSurvey | None, surveys: list[EngagementSurvey]) -> EngagementSurvey | None:
    """Adjacent dated wave only; never infer chronology from IDs or labels."""
    if not current or current.start_date is None or current.end_date is None or current.start_date > current.end_date:
        return None
    if sum(s.start_date == current.start_date for s in surveys) != 1:
        return None
    earlier = [s for s in surveys if s.start_date is not None and s.start_date < current.start_date]
    if not earlier:
        return None
    latest_start = max(s.start_date for s in earlier)
    candidates = [s for s in earlier if s.start_date == latest_start]
    if len(candidates) != 1:
        return None
    previous = candidates[0]
    if previous.end_date is None or previous.start_date > previous.end_date or previous.end_date >= current.start_date:
        return None
    return previous


class WorkspaceService:
    def __init__(self, repository):
        self.repository = repository

    def bundle(self, actor, subject_id):
        require_manager(actor)
        return self.repository.bundle(actor, subject_id)

    def overview(self, actor, subject_id):
        from datetime import date
        from .employee_overview import summarize
        require_manager(actor)
        return summarize(self.repository.overview_records(actor, subject_id), date.today())

    def engagement(self, actor, subject_id=None):
        require_manager(actor)
        bundle = EngagementBundle.model_validate(self.repository.engagement(actor, subject_id))
        for result in bundle.results:
            for item in result.items:
                item.response_distribution = response_distribution(item)
            result.category_aggregates = []
            for category_id, label, question_ids in ENGAGEMENT_CATEGORIES:
                means = [r.mean_score for r in result.items
                         if r.question_id in question_ids and r.mean_score is not None]
                result.category_aggregates.append(EngagementCategory(
                    category_id=category_id, label=label, question_ids=list(question_ids),
                    mean_score=fmean(means) if means else None, included_mean_count=len(means)))
            scored = sorted((r for r in result.items if r.mean_score is not None),
                            key=lambda r: (-r.mean_score, r.question_id))
            # Each recorded question mean has equal weight, regardless of counts
            # or stored suppression flags. Missing means contribute no value.
            result.scored_item_count = len(scored)
            result.engagement_mean = fmean(r.mean_score for r in scored) if scored else None
            result.strongest = [r.question_id for r in scored[:3]]
            result.opportunities = [r.question_id for r in scored[-2:]]
            result.fours = [r.question_id for r in result.items if r.response_count
                            and r.score_4_count is not None and r.score_4_count / r.response_count >= .4]
        surveys = {s.survey_id: s for s in bundle.surveys}
        results = {(r.group_id, r.survey_id): r for r in bundle.results}
        companies = [g.group_id for g in bundle.groups if g.group_type == 'Company']
        for result in bundle.results:
            previous = preceding_survey(surveys.get(result.survey_id), bundle.surveys)
            result.previous_survey_id = previous.survey_id if previous else None
            prior = results.get((result.group_id, previous.survey_id)) if previous else None
            company = results.get((companies[0], result.survey_id)) if len(companies) == 1 else None
            company_items = {item.question_id: item for item in company.items} if company else {}
            company_categories = {category.category_id: category for category in company.category_aggregates} if company else {}
            for item in result.items:
                other = company_items.get(item.question_id)
                other_mean = other.mean_score if other else None
                item.company_comparison = company_comparison(item.mean_score, other_mean, int(other_mean is not None))
            for category in result.category_aggregates:
                other = company_categories.get(category.category_id)
                category.company_comparison = company_comparison(category.mean_score,
                    other.mean_score if other else None, other.included_mean_count if other else 0)
            def difference(other: EngagementResult | None) -> float | None:
                if result.engagement_mean is None or other is None or other.engagement_mean is None:
                    return None
                return result.engagement_mean - other.engagement_mean
            result.previous_mean_delta = difference(prior)
            result.company_mean_delta = difference(company)
        return bundle

    def preparation_rows(self, scope, selection):
        from .access import DemoError
        categories = {'completed_task': 'project_tasks', 'open_task': 'project_tasks',
                      'support_request': 'self_assessments'}
        require_manager(scope.actor)
        if categories[selection] not in scope.categories:
            raise DemoError(403, 'insight_access_denied', 'Insight category unavailable.')
        return self.repository.preparation_rows(scope.actor, scope.subject_id, selection)

    def can_view_goals(self, scope):
        require_manager(scope.actor)
        if 'employee_goals' not in scope.categories:
            return False
        self.repository.require_report(scope.actor, scope.subject_id)
        return True

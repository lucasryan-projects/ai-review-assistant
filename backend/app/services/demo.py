"""Shared factual calculations used by the API and the pinned assistant tool."""
from datetime import date
from ..config import Settings
from ..demo_models import CurrentPersona, Dashboard, EmployeeSummary, Metric, Persona, PersonaList, ReportPage, Source
from ..repositories.demo import DemoRepository
from ..source_registry import reference_from_row
from .access import Actor, DemoError, PERSONAS, require_manager, unavailable
from .analytics import DEFINITIONS, DataContractError, calculate
from ..database import DatabaseUnavailable

class DemoService:
    def __init__(self, repository: DemoRepository, settings: Settings):
        self.repository, self.settings = repository, settings

    def personas(self) -> PersonaList:
        values = []
        for employee_id, role in PERSONAS.items():
            row = self.repository.employee(employee_id)
            if row:
                values.append(Persona(employee_id=employee_id, display_name=row['display_name'], role=role))
        return PersonaList(personas=values, assistant_mode=self.settings.assistant_mode)

    def resolve(self, employee_id: int) -> tuple[Actor, CurrentPersona]:
        role = PERSONAS.get(employee_id)
        row = self.repository.employee(employee_id) if role else None
        if row is None:
            raise DemoError(401, 'demo_selection_invalid', 'Select an available demo persona.')
        actor = Actor(employee_id, role)
        return actor, CurrentPersona(persona=Persona(employee_id=employee_id, display_name=row['display_name'], role=role), employee=EmployeeSummary(**row))

    def reports(self, actor: Actor, limit: int, after: int | None) -> ReportPage:
        require_manager(actor)
        rows = self.repository.reports(actor, limit, after)
        return ReportPage(reports=[EmployeeSummary(**r) for r in rows[:limit]],
                          next_after_employee_id=rows[limit-1]['employee_id'] if len(rows)>limit else None)

    def overview(self, actor: Actor, subject_id: int) -> Dashboard:
        require_manager(actor)
        if not -2147483648 <= subject_id <= 2147483647:
            raise unavailable()
        result = self.repository.overview(actor, subject_id)
        if result is None:
            raise unavailable()
        metrics, sources, gaps = {}, [], []
        for table, (counts, rows) in result['results'].items():
            is_task = table == 'project_tasks'
            try:
                metric = calculate(DEFINITIONS['task_completion' if is_task else 'training_completion'], counts)
            except DataContractError:
                raise DatabaseUnavailable('Database unavailable') from None
            statuses = dict(metric.statuses)
            total, denominator, completed = metric.total, metric.denominator, metric.completed
            key = 'tasks' if is_task else 'training'
            definition = metric.definition
            metrics[key] = Metric(total=total, completed=completed, denominator=denominator,
                completion_pct=metric.completion_pct,
                statuses=statuses, definition=definition)
            for r in rows:
                ref = reference_from_row(table, r)
                sources.append(Source(record_id=ref.record_id, record_type=ref.source_type,
                    label=ref.label, status=ref.status, date=ref.date, date_label='Completion date'))
            if total == 0:
                gaps.append(f'No {key} records are available for this employee.')
            if total > len(rows):
                gaps.append(f'{key.title()} evidence shows the 8 most recently assigned/created records; counts cover all {total} records.')
        gaps += ['All-time records; no review-period comparison or employee rating is calculated.',
                 'Feedback, reviews, notes, email and engagement data are excluded from this demonstration.']
        return Dashboard(employee=EmployeeSummary(**result['profile']), **result['context'],
            as_of=date.today(), sources=sources, data_gaps=gaps, **metrics)

import argparse
from functools import partial

from .conversation_starters import CONVERSATION_STARTERS, generate_starters
from .generation import AzureSynthesis
from .q12 import Q12
from .team import TeamScope, prepare_team
from .agenda import AGENDA
from ..ai.alpha import Scope
from ..ai.task_generation import GenerationUnavailable
from ..ai.text_sql_config import TextSqlConfigurationError
from ..config import ConfigurationError
from ..database import DatabaseUnavailable
from ..main import create_app
from ..services.access import DemoError

DEFINITIONS = {definition.key: definition for definition in (Q12, *AGENDA, CONVERSATION_STARTERS)}


def main():
    parser = argparse.ArgumentParser(description='Prepare a scoped overview insight')
    subject = parser.add_mutually_exclusive_group(required=True)
    subject.add_argument('--employee', type=int)
    subject.add_argument('--group', type=int)
    parser.add_argument('--survey', type=int)
    parser.add_argument('--manager', required=True, type=int)
    parser.add_argument('--type', choices=[*DEFINITIONS, "team-takeaways"], default=Q12.key)
    parser.add_argument('--regenerate', action='store_true')
    args = parser.parse_args()
    team = args.type == 'team-takeaways'
    if team != (args.group is not None) or team != (args.survey is not None):
        parser.error('team-takeaways requires --group and --survey. Employee insights require --employee.')
    provider = AzureSynthesis()
    try:
        app = create_app()
        if not app.state.settings.demo_identity_enabled:
            raise DemoError(403, 'demo_feature_disabled', 'Demo identity disabled.')
        actor, _ = app.state.demo_service.resolve(args.manager)
        if team:
            status, result = prepare_team(app.state.insights, TeamScope(actor, args.group, args.survey),
                                          provider, args.regenerate)
            print(f'{status} · {result.method} · provider calls={provider.calls}')
            return 0
        definition = DEFINITIONS[args.type]
        generate = partial(generate_starters, provider) if definition is CONVERSATION_STARTERS else provider
        status, record = app.state.insights.prepare(definition, Scope(actor, args.employee),
                                                   generate, regenerate=args.regenerate)
        print(f'{status} · {record.method} · {record.evidence.period} · provider calls={provider.calls}')
        return 0
    except (DemoError, GenerationUnavailable, ConfigurationError, TextSqlConfigurationError,
            DatabaseUnavailable, OSError) as error:
        reason = getattr(error, 'reason', getattr(error, 'code', type(error).__name__))
        print(f'Preparation failed · {reason} · provider calls={provider.calls}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

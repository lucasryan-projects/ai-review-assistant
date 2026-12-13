"""Entry point for the owner-run evaluation. With no arguments, print the historical plan."""
import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from . import review, runner
from .storage import utc_now
from .summary import summarize


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command')
    planning = commands.add_parser('plan', help='Print selection and request counts.')
    start = commands.add_parser('run', help='Start a unique run. Defaults to a bounded offline fixture.')
    for command in (planning, start):
        command.add_argument('--cases', nargs='+')
        command.add_argument('--repeats', type=int, default=2)
    start.add_argument('--live', action='store_true')
    start.add_argument('--base-url', default='http://127.0.0.1:8000')
    start.add_argument('--dataset')
    start.add_argument('--environment')
    start.add_argument('--deployment')
    start.add_argument('--q12-context', choices=('on', 'off'))
    start.add_argument('--references', type=Path)
    start.add_argument('--max-attempts', type=int)
    start.add_argument('--pace', type=int)
    resume = commands.add_parser('resume', help='Continue unattempted requests or explicitly retry transient errors.')
    judge = commands.add_parser('judge', help='Run fixture ratings or explicitly authorize paid judging.')
    packet = commands.add_parser('packet', help='Create blinded packet and blank ratings template.')
    summary = commands.add_parser('summary', help='Produce a private ledger and aggregate report.')
    for command in (resume, judge, packet, summary):
        command.add_argument('directory', type=Path)
    resume.add_argument('--live', action='store_true')
    resume.add_argument('--retry-transient', action='store_true')
    judge.add_argument('--live', action='store_true')
    judge.add_argument('--endpoint')
    judge.add_argument('--deployment')
    judge.add_argument('--max-calls', type=int)
    judge.add_argument('--pace', type=int, default=runner.JUDGE_PACE)
    packet.add_argument('--size', type=int, default=20)
    packet.add_argument('--seed', type=int, default=7)
    packet.add_argument('--all-policy', action='store_true')
    packet.add_argument('--fixture-ratings', action='store_true')
    summary.add_argument('--ratings', type=Path)
    direct = commands.add_parser('direct-sql', help='Opt-in direct Complete task check with independent read-only comparison.')
    direct.add_argument('--live', action='store_true', required=True)
    direct.add_argument('--dataset', required=True)
    return parser.parse_args()


def main():
    args = arguments()
    try:
        match args.command:
            case 'run':
                return runner.run(runner.start(args), live=args.live)
            case 'resume':
                return runner.run(args.directory, live=args.live, retry=args.retry_transient)
            case 'judge':
                return review.judge(args.directory, args)
            case 'packet':
                review.packet(args.directory, args.size, args.seed, args.all_policy, args.fixture_ratings)
            case 'summary':
                summarize(args.directory, args.ratings)
            case 'direct-sql':
                from .direct_sql import check
                return check(args.dataset)
            case _:
                print(json.dumps(runner.plan(getattr(args, 'cases', None), getattr(args, 'repeats', 2)), indent=2))
    except (ValidationError, KeyError, TypeError, json.JSONDecodeError):
        print('Invalid evaluation data or configuration. Check the runbook and artifact formats.', file=sys.stderr)
        return 2
    except BlockingIOError:
        print('Another operator process holds the run lock.', file=sys.stderr)
        return 2
    except (OSError, ValueError):
        # Some exception messages may include private configuration or file content.
        error = sys.exc_info()[1]
        if type(error) is ValueError and str(error).endswith('.') and '\n' not in str(error):
            print(str(error), file=sys.stderr)
        else:
            print('Evaluation setup or artifact operation failed. Check the runbook and local configuration.', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(f'Evaluation interrupted at {utc_now()}. Existing reservations were retained.', file=sys.stderr)
        return 130
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

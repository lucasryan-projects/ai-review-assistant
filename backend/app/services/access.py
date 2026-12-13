"""Replaceable demo catalog and deny-by-default manager policy, not authentication."""
from dataclasses import dataclass
from ..demo_models import Role

# Verified Active corporate IDs, 2026-10-28. Illustrative application roles only.
PERSONAS: dict[int, Role] = \
    {60: 'manager',
     69: 'employee',
     1: 'hr_admin'
     }
ACTOR_STATUSES = ('Active',)
TARGET_STATUSES = ('Active', 'Leave')

class DemoError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message

@dataclass(frozen=True)
class Actor:
    employee_id: int
    role: Role

def require_manager(actor: Actor) -> None:
    if not manager_capable(actor):
        raise DemoError(403, 'demo_access_denied', 'Select a Manager persona to view direct reports.')

def manager_capable(actor: Actor) -> bool:
    return (type(actor) is Actor and type(actor.employee_id) is int
            and actor.role in ('manager', 'hr_admin')
            and PERSONAS.get(actor.employee_id) == actor.role)

def is_admin(actor: Actor) -> bool:
    return manager_capable(actor) and actor.role == 'hr_admin'

def unavailable() -> DemoError:
    return DemoError(404, 'employee_unavailable', 'Employee unavailable in the current report scope.')

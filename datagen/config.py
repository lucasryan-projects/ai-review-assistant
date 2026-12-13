from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LEVELS = ("Entry", "Intermediate", "Senior", "Manager", "Director", "Executive")
DEPARTMENTS = (
    ("Retail Banking", 800, ("Branch Operations", "Consumer Lending", "Customer Service", "Digital Banking Support", "Deposit Operations")),
    ("Commercial Banking", 350, ("Business Lending", "Credit Underwriting", "Relationship Management", "Treasury Services", "Loan Servicing")),
    ("Wealth Management", 200, ("Financial Advisory", "Portfolio Management", "Investment Research", "Client Services")),
    ("Risk Management", 200, ("Credit Risk", "Market & Liquidity Risk", "Operational Risk", "Fraud Detection", "Enterprise Risk Analytics")),
    ("Technology & Data", 300, ("Software Engineering", "Data Engineering", "Data Analytics", "Cybersecurity", "IT Infrastructure", "Application Support")),
    ("Finance & Accounting", 150, ("Financial Reporting", "FP&A", "Corporate Treasury", "Tax", "Accounts Payable")),
    ("Compliance & Legal", 125, ("Regulatory Compliance", "AML/KYC", "Internal Audit", "Legal Affairs")),
    ("Human Resources", 100, ("Talent Acquisition", "HR Operations", "Learning & Development", "Compensation & Benefits", "Employee Relations")),
    ("Marketing & Strategy", 125, ("Digital Marketing", "Customer Insights", "Corporate Strategy", "Product Development")),
    ("Corporate Operations", 150, ("Procurement", "Facilities", "Vendor Management", "Business Continuity", "Executive Administration")),
)


@dataclass
class Config:
    seed: int = 4289
    simulation_start: date = date(2023, 10, 1)
    simulation_end: date = date(2026, 9, 30)
    reference_date: date = date(2026, 9, 30)
    company_size: int = 2500
    output_dir: Path = PROJECT_ROOT / "data"
    overwrite: bool = False
    project_count: int = 240
    tasks_per_project: int = 55
    training_per_employee_year: int = 2
    goals_per_employee_quarter: int = 1
    feedback_per_employee: int = 2
    promotion_probability: float = 0.28
    team_size_concentration: float = 14.0
    optional_text: bool = False
    departments: tuple = field(default_factory=lambda: DEPARTMENTS)

    @property
    def cutoff(self):
        return min(self.simulation_end, self.reference_date)

    def validate(self):
        if not self.simulation_start <= self.cutoff:
            raise ValueError("Simulation start must be on or before the end and reference dates")
        if not self.departments or any(weight <= 0 or not teams for _, weight, teams in self.departments):
            raise ValueError("Departments need positive weights and at least one team")
        minimum = 1 + len(self.departments) + sum(len(teams) for _, _, teams in self.departments)
        if self.company_size < minimum:
            raise ValueError(f"company_size must be at least {minimum} to staff the hierarchy")
        for name in ("project_count", "tasks_per_project", "training_per_employee_year", "goals_per_employee_quarter", "feedback_per_employee"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} cannot be negative")
        if not 0 <= self.promotion_probability <= 1:
            raise ValueError("promotion_probability must be between zero and one")
        if self.team_size_concentration <= 0:
            raise ValueError("team_size_concentration must be positive")

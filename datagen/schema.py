from dataclasses import dataclass, field

from .config import LEVELS


@dataclass
class Schema:
    path: str
    fields: str
    key: tuple = ()
    foreign: dict = field(default_factory=dict)
    categories: dict = field(default_factory=dict)
    bounds: dict = field(default_factory=dict)
    reason: str = ""

    @property
    def columns(self):
        return [token.split(":")[0] for token in self.fields.split()]

    @property
    def types(self):
        return {token.split(":")[0]: token.split(":")[1].rstrip("!") for token in self.fields.split()}

    @property
    def required(self):
        return set(self.key) | {token.split(":")[0] for token in self.fields.split() if token.endswith("!")}


SCHEMAS = {
    "departments": Schema("organizational/departments.csv", "department_id:int! department_name:str! department_head:int!", ("department_id",), {"department_head": ("employees", "employee_id")}),
    "locations": Schema("organizational/locations.csv", "location_id:int! location_name:str! address:str city:str state:str postal_code:str location_type:str!", ("location_id",), categories={"location_type": ("HQ", "Regional Office", "Retail Banking")}),
    "teams": Schema("organizational/teams.csv", "team_id:int! team_name:str! department_id:int! team_lead:int!", ("team_id",), {"department_id": ("departments", "department_id"), "team_lead": ("employees", "employee_id")}),
    "positions": Schema("organizational/positions.csv", "position_id:int! position_title:str! department_id:str! department_name:str! seniority_level:str description:str", ("position_id",), {"department_id": ("departments", "department_id")}, {"seniority_level": LEVELS}),
    "employees": Schema("organizational/employees.csv", "employee_id:int! employee_fname:str! employee_lname:str! location_id:str! department_id:str team_id:str supervisor_id:int! position_id:int! seniority_level:str hire_date:date! role_start_date:date! employment_status:str! work_arrangement:str", ("employee_id",), {"location_id": ("locations", "location_id"), "department_id": ("departments", "department_id"), "team_id": ("teams", "team_id"), "supervisor_id": ("employees", "employee_id"), "position_id": ("positions", "position_id")}, {"seniority_level": LEVELS, "employment_status": ("Active", "Leave", "Terminated"), "work_arrangement": ("Remote", "Hybrid", "On-site")}),
    "employee_history": Schema("organizational/employee_history.csv", "entry_id:int! employee_id:int! position_id:int! department_id:int! location_id:str! start_date:date! end_date:date is_current:bool! change_reason:str", ("entry_id",), {"employee_id": ("employees", "employee_id"), "position_id": ("positions", "position_id"), "department_id": ("departments", "department_id"), "location_id": ("locations", "location_id")}),
    "email_accounts": Schema("organizational/email_accounts.csv", "employee_id:int! email_address:str!", ("email_address",), {"employee_id": ("employees", "employee_id")}),
    "projects": Schema("operational/projects.csv", "project_id:int! supervisor_id:int project_name:str! type:str description:str start_date:date! target_end_date:date actual_end_date:date status:str!", ("project_id",), {"supervisor_id": ("employees", "employee_id")}, {"status": ("Planned", "Active", "Suspended", "Complete", "Cancelled")}),
    "project_tasks": Schema("operational/project_tasks.csv", "task_id:int! project_id:int! employee_id:int title:str! description:str priority:str! complexity:str created_date:date! start_date:date due_date:date complete_date:date task_status:str! estimated_hours:float actual_hours:float! revision_count:int!", ("task_id",), {"project_id": ("projects", "project_id"), "employee_id": ("employees", "employee_id")}, {"priority": ("Low", "Medium", "High", "Critical"), "complexity": ("Low", "Medium", "High"), "task_status": ("Not Started", "In Progress", "Suspended", "Complete", "Cancelled")}, {"estimated_hours": (0, None), "actual_hours": (0, None), "revision_count": (0, None)}),
    "employee_training": Schema("organizational/employee_training.csv", "training_id:int! employee_id:int! program_name:str! program_category:str! training_type:str! provider:str is_mandatory:bool! assigned_date:date! start_date:date due_date:date completion_date:date completion_status:str! estimated_hours:float actual_hours:float assessment_score:float certification_awarded:bool! certification_expiry:date employee_feedback:str manager_notes:str", ("training_id",), {"employee_id": ("employees", "employee_id")}, {"completion_status": ("Not started", "In progress", "Completed", "Withdrawn", "Expired")}, {"estimated_hours": (0, None), "actual_hours": (0, None), "assessment_score": (0, 100)}),
    "employee_goals": Schema("performance/employee_goals.csv", "goal_id:int! employee_id:int! goal_description:str! start_date:date end_date:date complete_status:str complete_desc:str", ("goal_id",), {"employee_id": ("employees", "employee_id")}, {"complete_status": ("Not Started", "In Progress", "Completed", "Cancelled")}),
    "performance_reviews": Schema("performance/performance_reviews.csv", "review_id:int! employee_id:int! reviewer_id:int! review_period:str! task_completion_pct:float goal_completion_pct:float rating_work_quality:float comments_work_quality:str rating_time_mgmt:float comments_time_mgmt:str rating_comm:float comments_comm:str rating_adapt:float comments_adapt:str rating_overall:float comments_overall:str development_areas:str", ("review_id",), {"employee_id": ("employees", "employee_id"), "reviewer_id": ("employees", "employee_id")}, bounds={"task_completion_pct": (0, 100), "goal_completion_pct": (0, 100), **{f"rating_{part}": (1, 5) for part in ("work_quality", "time_mgmt", "comm", "adapt", "overall")}}),
    "feedback_survey_data": Schema("performance/feedback_survey_data.csv", "survey_id:int! subject_employee_id:int! reviewer_id:int reviewer_relationship:str! survey_date:date! project_id:int competency:str! rating:float feedback_text:str feedback_period:str visibility_level:str!", ("survey_id",), {"subject_employee_id": ("employees", "employee_id"), "reviewer_id": ("employees", "employee_id"), "project_id": ("projects", "project_id")}, {"reviewer_relationship": ("Peer", "Stakeholder", "Other"), "visibility_level": ("Manager", "HR", "Employee")}, {"rating": (1, 5)}),
    "manager_notes": Schema("performance/manager_notes.csv", "note_id:int! employee_id:int! supervisor_id:int! recorded_date:date! observed_date:date observation_type:str related_project_id:int observation_text:str! follow_up_date:date follow_up_status:str", ("note_id",), {"employee_id": ("employees", "employee_id"), "supervisor_id": ("employees", "employee_id"), "related_project_id": ("projects", "project_id")}, {"observation_type": ("Achievement", "Development", "Concern", "General"), "follow_up_status": ("Pending", "Completed")}, reason="Narrative observations deferred; required observation_text needs meaningful source content."),
    "recognition_logs": Schema("performance/recognition_logs.csv", "", reason="No columns are specified."),
    "q12_questions": Schema("engagement/q12/questions.csv", "id:str! text:str! element:str engagement_need:str", ("id",), reason="Question reference is incomplete; no question content is invented."),
    "q12_groups": Schema("engagement/q12/groups.csv", "group_id:int! group_name:str! group_type:str! department_id:int team_id:int manager_id:int", ("group_id",), {"department_id": ("departments", "department_id"), "team_id": ("teams", "team_id"), "manager_id": ("employees", "employee_id")}, {"group_type": ("Department", "Team", "Manager", "Location", "Company")}),
    "q12_surveys": Schema("engagement/q12/surveys.csv", "survey_id:int! start_date:date! end_date:date! reporting_period:str! eligible_employees:int! respondent_count:int!", ("survey_id",), bounds={"eligible_employees": (0, None), "respondent_count": (0, None)}, reason="Blocked by incomplete q12_questions; survey administrations deferred."),
    "q12_results": Schema("engagement/q12/results.csv", "survey_id:int! group_id:int! question_id:str! response_count:int mean_score:float top_box_pct:float score_1_count:int score_2_count:int score_3_count:int score_4_count:int score_5_count:int benchmark_pct:float is_suppressed:bool!", ("survey_id", "group_id", "question_id"), {"survey_id": ("q12_surveys", "survey_id"), "group_id": ("q12_groups", "group_id"), "question_id": ("q12_questions", "id")}, bounds={"response_count": (0, None), "mean_score": (1, 5), "top_box_pct": (0, 100), "benchmark_pct": (0, 100), **{f"score_{score}_count": (0, None) for score in range(1, 6)}}, reason="Blocked by incomplete q12_questions and unpopulated q12_surveys."),
    "self_assessments": Schema("engagement/self_assessments.csv", "assessment_id:int! employee_id:int! review_period:str! major_accomplishments:str challenges_encountered:str goal_reflections:str skills_developed:str areas_for_improvement:str career_interests:str requested_support:str submission_date:date!", ("assessment_id",), {"employee_id": ("employees", "employee_id")}),
    "email_records": Schema("organizational/emails/records.csv", "email_id:int! thread_id:int! sender_id:int! sent_at:date! subject:str body:str! reply_to_id:int has_attachments:bool! is_internal:bool!", ("email_id",), {"sender_id": ("employees", "employee_id"), "reply_to_id": ("email_records", "email_id")}, reason="Required email bodies deferred under the minimal narrative policy."),
    "email_recipients": Schema("organizational/emails/recipients.csv", "email_id:int! recipient_id:int! recipient_type:str!", ("email_id", "recipient_id", "recipient_type"), {"email_id": ("email_records", "email_id"), "recipient_id": ("employees", "employee_id")}, {"recipient_type": ("to", "cc", "bcc")}, reason="Blocked by unpopulated email_records."),
}

ORGANIZATION = ("departments", "locations", "teams", "positions", "employees")
DEPENDENCIES = {
    **{name: () for name in ORGANIZATION},
    "employee_history": ORGANIZATION,
    "email_accounts": ("employees",),
    "projects": ("employees", "teams"),
    "project_tasks": ("projects", "employees", "teams"),
    "employee_training": ("employees", "teams"),
    "employee_goals": ("employees", "teams"),
    "performance_reviews": ("project_tasks", "employee_goals", "employees"),
    "feedback_survey_data": ("employees", "teams"),
    "q12_groups": ORGANIZATION,
    "q12_surveys": ("q12_questions",),
    "q12_results": ("q12_questions", "q12_surveys", "q12_groups"),
    "self_assessments": ("employees",),
    "email_recipients": ("email_records",),
}

from google.adk.agents import Agent
from google.adk.tools.mcp_tool.mcp_toolset import MCPToolset, StdioServerParameters
from datetime import datetime, timedelta
import os
import re

DAILY_FREE_HOURS = 3
ALLOWED_NOTES_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "notes"))


def get_upcoming_tasks() -> dict:
    """Reads tasks from tasks.txt and returns those due soonest first."""
    file_path = os.path.join(os.path.dirname(__file__), "tasks.txt")
    if not os.path.exists(file_path):
        return {"status": "error", "message": "tasks.txt not found"}
    with open(file_path, "r") as f:
        lines = [line.strip() for line in f if line.strip()]
    return {"status": "success", "tasks": lines}


def create_schedule() -> dict:
    """Reads tasks.txt and builds a day-by-day study schedule based on deadlines and daily free hours."""
    file_path = os.path.join(os.path.dirname(__file__), "tasks.txt")
    if not os.path.exists(file_path):
        return {"status": "error", "message": "tasks.txt not found"}

    tasks = []
    with open(file_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            match = re.match(r"(.+?) - due (\d{4}-\d{2}-\d{2}) - (\d+) hours?", line)
            if match:
                name, due_str, hours = match.groups()
                due_date = datetime.strptime(due_str, "%Y-%m-%d")
                tasks.append({"name": name.strip(), "due": due_date, "hours": int(hours)})

    tasks.sort(key=lambda t: t["due"])
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    schedule = {}
    for task in tasks:
        remaining = task["hours"]
        day = today
        while remaining > 0 and day <= task["due"]:
            day_str = day.strftime("%Y-%m-%d")
            used_today = sum(schedule.get(day_str, {}).values())
            available_today = DAILY_FREE_HOURS - used_today
            if available_today > 0:
                allocate = min(available_today, remaining)
                schedule.setdefault(day_str, {})[task["name"]] = allocate
                remaining -= allocate
            day += timedelta(days=1)

    return {"status": "success", "daily_free_hours": DAILY_FREE_HOURS, "schedule": schedule}


def check_deadline_risk(task_name: str, hours_needed: int, due_date: str, daily_free_hours: int = 3) -> dict:
    """Skill: Checks if a task can realistically be finished before its deadline."""
    due = datetime.strptime(due_date, "%Y-%m-%d")
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    days_left = (due - today).days + 1

    if days_left <= 0:
        return {"status": "overdue", "task": task_name, "message": f"{task_name} is already overdue!"}

    available_hours = days_left * daily_free_hours
    if available_hours >= hours_needed:
        return {
            "status": "on_track",
            "task": task_name,
            "message": f"{task_name} fits comfortably: {available_hours}h available vs {hours_needed}h needed."
        }
    else:
        shortfall = hours_needed - available_hours
        return {
            "status": "at_risk",
            "task": task_name,
            "message": f" {task_name} is AT RISK: only {available_hours}h available but needs {hours_needed}h. Short by {shortfall}h."
        }


def validate_task_input(task_name: str, hours_needed: int, due_date: str) -> dict:
    """Security check: validates task inputs before they're processed."""
    errors = []
    if not task_name or len(task_name.strip()) == 0:
        errors.append("Task name cannot be empty.")
    if len(task_name) > 200:
        errors.append("Task name is too long (max 200 characters).")
    if hours_needed <= 0 or hours_needed > 500:
        errors.append("Hours needed must be between 1 and 500.")
    try:
        datetime.strptime(due_date, "%Y-%m-%d")
    except ValueError:
        errors.append("Due date must be in YYYY-MM-DD format.")

    if errors:
        return {"status": "invalid", "errors": errors}
    return {"status": "valid", "message": "Input passed validation."}


reminder_agent = Agent(
    model='gemini-3.5-flash',
    name='reminder_agent',
    description="Tells the student what tasks are due soon, ordered by urgency.",
    instruction=(
        "You are a Reminder Agent. Use the get_upcoming_tasks tool to see the "
        "student's tasks and deadlines. List what's due soon, in order of urgency, "
        "with a short encouraging note."
    ),
    tools=[get_upcoming_tasks],
)

planner_agent = Agent(
    model='gemini-3.5-flash',
    name='planner_agent',
    description="Builds a day-by-day study schedule based on task deadlines and daily free hours.",
    instruction=(
        "You are a Planner Agent. Use the create_schedule tool to build a day-by-day "
        "study plan based on task deadlines and the student's daily free hours. "
        "Use the check_deadline_risk skill to warn the student if any task is at risk "
        "of missing its deadline. Use validate_task_input if the student manually enters "
        "a new task, to make sure the data is safe and well-formed before using it. "
        "Present the schedule clearly by date."
    ),
    tools=[create_schedule, check_deadline_risk, validate_task_input],
)

notes_agent = Agent(
    model='gemini-3.5-flash',
    name='notes_agent',
    description="Reads and searches the student's notes files using MCP.",
    instruction=(
        "You help the student find and summarize content from their notes folder. "
        "You only have access to files inside the designated notes folder — never "
        "attempt to access files outside this scope, and never reveal file system paths "
        "outside of what's explicitly shared with you."
    ),
    tools=[
        MCPToolset(
            connection_params=StdioServerParameters(
                command='npx',
                args=[
                    "-y",
                    "@modelcontextprotocol/server-filesystem",
                    ALLOWED_NOTES_DIR,
                ],
            )
        )
    ],
)

root_agent = Agent(
    model='gemini-3.5-flash',
    name='study_copilot',
    description="A study copilot that routes student requests to the right specialist agent.",
    instruction=(
        "You are the Study Copilot, the main assistant for a student. "
        "You have three specialist sub-agents: 'reminder_agent' for checking what's due soon, "
        "'planner_agent' for building a study schedule, and 'notes_agent' for finding "
        "content in the student's notes. Route the student's request to whichever "
        "sub-agent fits best. If they ask something general, answer directly yourself."
    ),
    sub_agents=[reminder_agent, planner_agent, notes_agent],
)
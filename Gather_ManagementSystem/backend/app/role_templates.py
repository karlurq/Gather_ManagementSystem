"""Ready-made team plans, so an organizer doesn't start from a blank page.

Each role: (name, area, headcount, reports to, setup minutes before the start, duties, tasks).
Each task: (title, phase, due offset, priority). The offset is measured from the event start for
"before" and "during" tasks, and from the event end for "after" tasks.
"""
from datetime import timedelta

DAYS, HOURS = (lambda n: timedelta(days=n)), (lambda n: timedelta(hours=n))
LEAD = "Event Director"

_ROLES = {
    "director": (LEAD, "Leadership", 1, None, 120,
                 ["Owns the overall plan and final decisions", "Runs the team briefing", "Handles escalations on the day"],
                 [("Confirm every role has a person", "before", -DAYS(7), "high"),
                  ("Brief the team and walk through the run sheet", "before", -DAYS(1), "high"),
                  ("Hold the wrap-up review", "after", DAYS(3), "normal")]),
    "program": ("Program Lead", "Program", 1, LEAD, 60,
                ["Owns the agenda and keeps sessions on time", "Cues hosts and speakers"],
                [("Finalize the agenda", "before", -DAYS(10), "high"),
                 ("Send speakers their call time and requirements", "before", -DAYS(3), "normal")]),
    "host": ("Host / Emcee", "Program", 1, "Program Lead", 60,
             ["Opens and closes the event", "Introduces speakers and fills gaps"],
             [("Prepare the script and introductions", "before", -DAYS(2), "normal")]),
    "speakers": ("Speaker Liaison", "Program", 1, "Program Lead", 90,
                 ["Meets speakers on arrival", "Gets each speaker to the right room on time"],
                 [("Collect speaker slides", "before", -DAYS(3), "normal"),
                  ("Send thank-you notes to speakers", "after", DAYS(2), "low")]),
    "registration": ("Registration & Check-in", "Guest services", 2, LEAD, 90,
                     ["Runs the entrance desk", "Checks tickets and records arrivals", "Looks after the waitlist at the door"],
                     [("Test ticket scanning on the day's devices", "before", -DAYS(1), "high"),
                      ("Set up the check-in desk", "during", -HOURS(1), "high")]),
    "venue": ("Venue & Logistics", "Operations", 1, LEAD, 180,
              ["Owns the venue booking, room layout and signage", "Coordinates deliveries and pack-down"],
              [("Confirm the venue booking and access time", "before", -DAYS(7), "high"),
               ("Set up rooms and signage", "during", -HOURS(2), "high"),
               ("Pack down and return the venue", "after", HOURS(3), "normal")]),
    "tech": ("Technical & AV", "Operations", 1, "Venue & Logistics", 120,
             ["Runs sound, projection and internet", "Fixes technical problems during sessions"],
             [("List the equipment needed", "before", -DAYS(7), "normal"),
              ("Sound and projector check", "during", -HOURS(1), "high")]),
    "food": ("Food & Beverage", "Operations", 1, "Venue & Logistics", 90,
             ["Orders and receives food and drinks", "Keeps water and refreshments stocked"],
             [("Confirm the headcount with the caterer", "before", -DAYS(3), "high")]),
    "marketing": ("Marketing & Communications", "Marketing", 1, LEAD, 0,
                  ["Promotes the event", "Sends updates to registered people", "Collects photos"],
                  [("Announce the event", "before", -DAYS(14), "normal"),
                   ("Send the reminder message", "before", -DAYS(1), "normal"),
                   ("Share photos and a thank-you message", "after", DAYS(2), "low")]),
    "finance": ("Finance Officer", "Finance", 1, LEAD, 0,
                ["Tracks the budget", "Pays suppliers and keeps receipts"],
                [("Approve the budget", "before", -DAYS(14), "high"),
                 ("Record actual costs and settle payments", "after", DAYS(5), "high")]),
    "safety": ("Safety & First Aid", "Safety", 1, LEAD, 60,
               ["Knows the exits and the emergency plan", "Provides first aid and logs incidents"],
               [("Check exits, first-aid kit and emergency contacts", "during", -HOURS(1), "high")]),
}

# key -> (label, description, role keys)
TEMPLATES = {
    "essential": ("Essential team", "A small event: director, check-in, venue and communications.",
                  ["director", "registration", "venue", "marketing"]),
    "workshop": ("Workshop or seminar", "Adds a program lead, technical support and refreshments.",
                 ["director", "program", "speakers", "registration", "venue", "tech", "food", "marketing"]),
    "conference": ("Full conference", "Every role, from the host to finance and safety.", list(_ROLES)),
}


def template_list() -> list[dict]:
    return [{"key": key, "label": label, "description": description, "roles": [_ROLES[r][0] for r in roles]}
            for key, (label, description, roles) in TEMPLATES.items()]


def roles_in(key: str) -> list[dict]:
    return [dict(zip(("name", "area", "headcount", "reports_to", "setup_minutes", "duties", "tasks"), _ROLES[r]))
            for r in TEMPLATES[key][2]]

"""Greenhouse apply form selectors."""

FIELDS: dict[str, list[str]] = {
    "name": [],
    "first_name": ["#first_name", "input[name='first_name']", "input[name='job_application[first_name]']"],
    "last_name": ["#last_name", "input[name='last_name']", "input[name='job_application[last_name]']"],
    "email": ["#email", "input[name='email']", "input[name='job_application[email]']"],
    "phone": ["#phone", "input[name='phone']", "input[name='job_application[phone]']"],
    "location": [
        "#location",
        "input[name='location']",
        "input[name='job_application[location]']",
        "#candidate-location",
        "internal:label=/^(\\*\\s*)?(current )?location/i",
    ],
    "linkedin": [
        "#linkedin",
        "input[name='job_application[urls][LinkedIn]']",
        "input[name*='LinkedIn']",
        "input[name*='linkedin']",
        "internal:label=/linkedin/i",
    ],
    "github": [
        "#github",
        "input[name='job_application[urls][GitHub]']",
        "input[name*='GitHub']",
        "input[name*='github']",
        "internal:label=/github/i",
    ],
    "website": [
        "#website",
        "input[name='job_application[urls][Website]']",
        "input[name*='Website']",
        "input[name*='website']",
        "internal:label=/^(\\*\\s*)?(website|portfolio)/i",
    ],
    "resume": ["#resume", "input[type='file'][name='resume']", "input[type='file'][name*='resume']"],
    "cover_letter": [
        "#cover_letter",
        "input[type='file'][name='cover_letter']",
        "input[type='file'][name*='cover_letter']",
        "textarea[name='cover_letter_text']",
        "#cover_letter_text",
    ],
}

CONFIRMATION: list[str] = [
    "/confirmation",
    "application_confirmation",
    "thank you for applying",
    "application submitted",
]

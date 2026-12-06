"""Ashby apply form selectors."""

FIELDS: dict[str, list[str]] = {
    "name": ["#_systemfield_name", "input[name='_systemfield_name']"],
    "first_name": ["#firstName", "input[name='firstName']", "input[name='first_name']"],
    "last_name": ["#lastName", "input[name='lastName']", "input[name='last_name']"],
    "email": ["#_systemfield_email", "#email", "input[name='email']", "input[type='email']"],
    "phone": ["#phone", "input[name='phone']", "input[type='tel']"],
    "location": [
        "#_systemfield_location",
        "#location",
        "input[name='location']",
        "internal:label=/^(\\*\\s*)?(current )?location/i",
    ],
    "linkedin": ["input[name='linkedinUrl']", "#linkedin", "input[name*='linkedin']", "internal:label=/linkedin/i"],
    "github": ["input[name='githubUrl']", "#github", "input[name*='github']", "internal:label=/github/i"],
    "website": [
        "input[name='websiteUrl']",
        "#website",
        "input[name*='website']",
        "internal:label=/^(\\*\\s*)?(website|portfolio)/i",
    ],
    "resume": [
        "#_systemfield_resume",
        "#resume",
        "input[type='file'][name='resume']",
        "input[type='file'][name*='resume']",
    ],
    "cover_letter": [
        "#coverLetter",
        "input[type='file'][name='cover_letter']",
        "input[type='file'][name*='cover']",
        "textarea[name*='cover']",
    ],
}

CONFIRMATION: list[str] = [
    "/application/confirmation",
    "thank you for applying",
    "application submitted",
]

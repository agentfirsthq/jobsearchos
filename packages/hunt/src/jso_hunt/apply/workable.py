"""Workable apply form selectors."""

FIELDS: dict[str, list[str]] = {
    "name": [],
    "first_name": ["#firstname", "input[name='firstname']", "input[name='first_name']"],
    "last_name": ["#lastname", "input[name='lastname']", "input[name='last_name']"],
    "email": ["#email", "input[name='email']", "input[type='email']"],
    "phone": ["#phone", "input[name='phone']", "input[type='tel']"],
    "location": [
        "#address",
        "input[name='address']",
        "input[name='location']",
        "internal:label=/^(\\*\\s*)?(current )?location/i",
    ],
    "linkedin": ["#linkedin", "input[name='linkedin']", "input[name*='linkedin']", "internal:label=/linkedin/i"],
    "github": ["#github", "input[name='github']", "input[name*='github']", "internal:label=/github/i"],
    "website": [
        "#website",
        "input[name='website']",
        "input[name*='website']",
        "internal:label=/^(\\*\\s*)?(website|portfolio)/i",
    ],
    "resume": [
        "input[type='file'][data-ui='resume']",
        "#resume",
        "input[type='file'][name='resume']",
        "input[type='file'][name*='resume']",
    ],
    "cover_letter": [
        "#cover_letter",
        "input[type='file'][name='cover_letter']",
        "input[type='file'][name*='cover']",
        "textarea[name='cover_letter']",
        "textarea[name*='cover']",
    ],
}

CONFIRMATION: list[str] = [
    "/confirmation",
    "thank you for applying",
    "application submitted",
]

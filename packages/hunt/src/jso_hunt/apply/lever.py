"""Lever apply form selectors."""

FIELDS: dict[str, list[str]] = {
    "name": ["input[name='name']"],
    "first_name": ["#first_name", "input[name='first_name']", "input[id='first_name']"],
    "last_name": ["#last_name", "input[name='last_name']", "input[id='last_name']"],
    "email": ["#email", "input[name='email']", "input[type='email']"],
    "phone": ["#phone", "input[name='phone']", "input[type='tel']"],
    "location": ["#location-input", "#location", "input[name='location']"],
    "linkedin": ["input[name='urls[LinkedIn]']", "input[name*='LinkedIn']", "input[name*='linkedin']"],
    "github": ["input[name='urls[GitHub]']", "input[name*='GitHub']", "input[name*='github']"],
    "website": [
        "input[name='urls[Portfolio]']",
        "input[name='urls[Website]']",
        "input[name*='Portfolio']",
        "input[name*='website']",
    ],
    "resume": [
        "#resume-upload-input",
        "#resume",
        "input[type='file'][name='resume']",
        "input[type='file'][name*='resume']",
    ],
    "cover_letter": [
        "#cover_letter",
        "input[type='file'][name='cover_letter']",
        "input[type='file'][name*='cover']",
        "textarea[name='comments']",
    ],
}

CONFIRMATION: list[str] = [
    "/thanks",
    "thank you for applying",
    "application submitted",
]

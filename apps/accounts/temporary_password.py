"""Cryptographically random 6-digit temporary password generator."""

import secrets

from django.contrib.auth.password_validation import CommonPasswordValidator
from django.core.exceptions import ValidationError

_COMMON_PASSWORD_VALIDATOR = CommonPasswordValidator()
TEMPORARY_PASSWORD_DIGITS = 6


def generate_temporary_password() -> str:
    """Return a cryptographically random 6-digit temporary credential."""
    upper = 10**TEMPORARY_PASSWORD_DIGITS
    while True:
        candidate = f"{secrets.randbelow(upper):0{TEMPORARY_PASSWORD_DIGITS}d}"
        if len(set(candidate)) == 1:
            continue
        try:
            _COMMON_PASSWORD_VALIDATOR.validate(candidate)
        except ValidationError:
            continue
        return candidate

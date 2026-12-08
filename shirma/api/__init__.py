"""API: /api/v1/anonymize и /api/v1/restore.

Вход только по заголовку ``Authorization: Bearer``, cookie не учитываются,
поэтому CSRF для этого blueprint отключается в ``create_app``.
"""

from flask import Blueprint

bp = Blueprint("api", __name__, url_prefix="/api/v1")

from shirma.api import errors, views  # noqa: E402, F401

"""Замена метками и восстановление: чистые функции."""

from shirma.masking.mask import mask_spans
from shirma.masking.restore import restore_text

__all__ = ["mask_spans", "restore_text"]

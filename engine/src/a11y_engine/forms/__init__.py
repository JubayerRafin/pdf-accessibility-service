"""Fillable forms: name every field from its visible label and tag every widget."""

from a11y_engine.forms.plan import PLACEHOLDER_NAME, FormField, FormPlan, FormWidget
from a11y_engine.forms.tags import FormsReport, apply_forms

__all__ = ["PLACEHOLDER_NAME", "FormField", "FormPlan", "FormWidget", "FormsReport", "apply_forms"]

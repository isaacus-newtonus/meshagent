"""Geometry analysis and feature detection tools."""

from ..planar_evaluator import CASES
from ..schemas import GeometrySpec, ToolResult
from ..errors import ValidationError
from .base import Tool


class AnalyzeGeometryTool(Tool):
    name = "analyze_geometry"
    version = "1.0.0"
    description = "Describe a supported planar reference geometry and its analytic area."
    input_schema = {"type": "object", "additionalProperties": False,
                    "required": ["case"], "properties": {"case": {"type": "string", "enum": sorted(CASES)}}}
    output_schema = {"type": "object", "required": ["geometry"], "properties": {"geometry": {"type": "object"}}}

    def validate_input(self, inputs):
        super().validate_input(inputs)
        if set(inputs) != {"case"}:
            raise ValidationError("analyze_geometry requires exactly the case field")
        if inputs["case"] not in CASES:
            raise ValidationError(f"case must be one of {sorted(CASES)}")

    def run(self, inputs, context):
        geometry = GeometrySpec.from_case(inputs["case"])
        return ToolResult.success({"geometry": geometry.to_dict()})


class DetectFeaturesTool(Tool):
    name = "detect_features"
    version = "1.0.0"
    description = "Detect holes, concave corners, narrow gaps, and characteristic scales."
    input_schema = {"type": "object", "additionalProperties": False,
                    "required": ["case"], "properties": {"case": {"type": "string", "enum": sorted(CASES)}}}
    output_schema = {"type": "object", "required": ["features"], "properties": {"features": {"type": "object"}}}

    def validate_input(self, inputs):
        Tool.validate_input(self, inputs)
        if set(inputs) != {"case"}:
            raise ValidationError("detect_features requires exactly the case field")
        if inputs["case"] not in CASES:
            raise ValidationError(f"case must be one of {sorted(CASES)}")

    def run(self, inputs, context):
        geometry = GeometrySpec.from_case(inputs["case"])
        return ToolResult.success({"features": geometry.features, "boundaries": list(geometry.boundaries)})

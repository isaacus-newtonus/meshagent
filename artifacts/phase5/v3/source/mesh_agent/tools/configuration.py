"""Pure tools for constructing and validating mesh constraints."""

from ..errors import ValidationError
from ..schemas import MeshConstraints, ToolResult
from .base import Tool


class SetGlobalSizeTool(Tool):
    name = "set_global_size"
    version = "1.0.0"
    description = "Set the global target mesh size in millimetres."
    input_schema = {"type": "object", "additionalProperties": False,
                    "required": ["constraints", "global_size_mm"],
                    "properties": {"constraints": {"type": "object"},
                                   "global_size_mm": {"type": "number", "exclusiveMinimum": 0}}}
    output_schema = {"type": "object", "required": ["constraints"], "properties": {"constraints": {"type": "object"}}}

    def validate_input(self, inputs):
        super().validate_input(inputs)
        if set(inputs) != {"constraints", "global_size_mm"}:
            raise ValidationError("set_global_size requires constraints and global_size_mm")
        if not isinstance(inputs["constraints"], dict):
            raise ValidationError("constraints must be an object")
        MeshConstraints.from_dict(inputs["constraints"] | {"global_size_mm": inputs["global_size_mm"]})

    def run(self, inputs, context):
        constraints = MeshConstraints.from_dict(inputs["constraints"] | {"global_size_mm": inputs["global_size_mm"]})
        return ToolResult.success({"constraints": constraints.to_dict()})


class SetLocalSizeTool(Tool):
    name = "set_local_size"
    version = "1.0.0"
    description = "Set local target size and transition distance in millimetres."
    input_schema = {"type": "object", "additionalProperties": False,
                    "required": ["constraints", "local_size_mm"],
                    "properties": {"constraints": {"type": "object"},
                                   "local_size_mm": {"type": "number", "exclusiveMinimum": 0},
                                   "transition_distance_mm": {"type": "number", "exclusiveMinimum": 0}}}
    output_schema = {"type": "object", "required": ["constraints"], "properties": {"constraints": {"type": "object"}}}

    def validate_input(self, inputs):
        super().validate_input(inputs)
        if not {"constraints", "local_size_mm"} <= set(inputs) or set(inputs) - {"constraints", "local_size_mm", "transition_distance_mm"}:
            raise ValidationError("set_local_size received invalid fields")
        if not isinstance(inputs["constraints"], dict):
            raise ValidationError("constraints must be an object")
        update = {"local_size_mm": inputs["local_size_mm"]}
        if "transition_distance_mm" in inputs:
            update["transition_distance_mm"] = inputs["transition_distance_mm"]
        MeshConstraints.from_dict(inputs["constraints"] | update)

    def run(self, inputs, context):
        update = {"local_size_mm": inputs["local_size_mm"]}
        if "transition_distance_mm" in inputs:
            update["transition_distance_mm"] = inputs["transition_distance_mm"]
        constraints = MeshConstraints.from_dict(inputs["constraints"] | update)
        return ToolResult.success({"constraints": constraints.to_dict()})


class SetMeshAlgorithmTool(Tool):
    name = "set_mesh_algorithm"
    version = "1.0.0"
    description = "Select a supported two-dimensional mesh algorithm."
    input_schema = {"type": "object", "additionalProperties": False,
                    "required": ["constraints", "algorithm"],
                    "properties": {"constraints": {"type": "object"},
                                   "algorithm": {"type": "string", "enum": ["frontal-delaunay", "delaunay"]}}}
    output_schema = {"type": "object", "required": ["constraints"], "properties": {"constraints": {"type": "object"}}}

    def validate_input(self, inputs):
        super().validate_input(inputs)
        if set(inputs) != {"constraints", "algorithm"}:
            raise ValidationError("set_mesh_algorithm requires constraints and algorithm")
        if not isinstance(inputs["constraints"], dict):
            raise ValidationError("constraints must be an object")
        MeshConstraints.from_dict(inputs["constraints"] | {"algorithm": inputs["algorithm"]})

    def run(self, inputs, context):
        constraints = MeshConstraints.from_dict(inputs["constraints"] | {"algorithm": inputs["algorithm"]})
        return ToolResult.success({"constraints": constraints.to_dict()})

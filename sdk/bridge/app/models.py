from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolParam:
    name: str
    location: str          # query | path | body
    type: str              # string | integer | number | boolean | array | object
    required: bool = False
    description: str = ""
    items_type: str = "string"  # element type when type == "array"


@dataclass
class Tool:
    name: str              # AI-friendly name e.g. "get_invoices"
    description: str       # AI-readable description
    method: str            # GET | POST | PUT | PATCH | DELETE
    path: str              # /api/v1/invoices
    params: list[ToolParam] = field(default_factory=list)
    category: str = "general"
    sensitivity: str = "internal"   # public | internal | confidential | restricted
    enabled: bool = True
    is_write: bool = False          # POST/PUT/PATCH/DELETE — disabled by default
    flow_notes: str = ""            # developer hint to the LLM about how/when to call this tool

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "method": self.method,
            "path": self.path,
            "params": [p.__dict__ for p in self.params],
            "category": self.category,
            "sensitivity": self.sensitivity,
            "enabled": self.enabled,
            "is_write": self.is_write,
            "flow_notes": self.flow_notes,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Tool":
        params = [ToolParam(**p) for p in data.get("params", [])]
        return cls(
            name=data["name"],
            description=data["description"],
            method=data["method"],
            path=data["path"],
            params=params,
            category=data.get("category", "general"),
            sensitivity=data.get("sensitivity", "internal"),
            enabled=data.get("enabled", True),
            is_write=data.get("is_write", False),
            flow_notes=data.get("flow_notes", ""),
        )

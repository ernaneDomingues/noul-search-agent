"""Bind the workflow executor to the same validated tool calls used by the local CLI."""

from noul import registry


def _read_only(tool: str, args: dict) -> None:
    if registry.call_writes(tool, args):
        raise ValueError(f"Use the individual {tool} tool for a write operation")


def validate(tool: str, args: dict, bindings: set[str]) -> None:
    _read_only(tool, args)
    if not bindings:
        registry.check_args(tool, args)
        return
    desc = registry.REGISTRY[tool]
    if args.keys() & bindings:
        raise ValueError(f"Ambiguous argument binding for {tool}")
    fields = args.keys() | bindings
    if fields - desc.input.model_fields.keys() or any(
        field.is_required() and key not in fields for key, field in desc.input.model_fields.items()
    ):
        raise ValueError(f"Invalid workflow argument names for {tool}")
    if bindings & {*desc.file_args, *desc.folder_args, *desc.write_args}:
        raise ValueError("Tool output cannot select a file, folder or write destination")


def read(tool: str, args: dict):
    _read_only(tool, args)
    return registry.call(tool, args)

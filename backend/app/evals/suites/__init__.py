"""Suite configs (``<name>.toml``) and their adapters (``<name>.py``).

An adapter has two functions:

- ``build_call(case_input) -> (args, kwargs)``: the target's arguments.
- ``to_actual(result) -> dict``: the target's return value as JSON, for scoring and storage.
"""

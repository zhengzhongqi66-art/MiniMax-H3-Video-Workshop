"""Schema builder that does not publish a Comfy node id in source assignments.

The workbench calls these classes directly. They stay out of the plugin entry
mapping, and the RH node scan must not treat them as extra nodes.
"""


def hidden_schema(**fields):
    name = fields.pop("runtime_name")
    payload = dict(fields)
    payload["node_id"] = name
    from comfy_api.latest import io
    return io.Schema(**payload)

from __future__ import annotations


def capabilities_line(server_tools_count: int, server_prompts_count: int, server_resources_count: int) -> str:
    capabilities = [name for name, count in (("tools", server_tools_count), ("resources", server_resources_count),
                                             ("prompts", server_prompts_count)) if count > 0]
    return f"Capabilities: {' · '.join(capabilities) if capabilities else 'none'}"


__all__ = ["capabilities_line"]

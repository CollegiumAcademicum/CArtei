from django.core import checks


@checks.register("cartei")
def role_groups_reachable(app_configs, **kwargs):
    """A role whose group never syncs silently grants nobody anything (CArtei#242, #255)."""
    from app.auth import unreachable_role_groups
    return [
        checks.Error(
            f"Role {role!r} maps to {names}, which login never syncs.",
            hint="Add a CARTEI_*_GROUP setting + RIGHTS_GROUP_SETTINGS entry, or use an ag./gr./in. group.",
            id="cartei.E001",
        )
        for role, names in unreachable_role_groups().items()
    ]

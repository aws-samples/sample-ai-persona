"""Who sees a persona's profile details.

A persona whose owner turned on ``profile_hidden`` shows only its name,
occupation, tags and avatar to readers who cannot manage it (share recipients
and members reading it through a share), and those readers cannot open its
detail page or export it. People who manage it (the owner and holders of
``resource:manage_all``) see everything, since editing needs it.

Shared by the persona and discussion managers, so the screens never decide
this one by one. Running AI with the persona is not affected: the AI always
gets the full profile.
"""

from ...models.authz import AccessTarget, Principal, ResourceType
from ...models.errors import AccessDeniedError
from ...models.persona import Persona
from .access_policy import AccessPolicy


def persona_target(persona: Persona) -> AccessTarget:
    """The access target of a persona already read."""
    return AccessTarget(
        resource_type=ResourceType.PERSONA,
        resource_id=persona.id,
        owner_sub=persona.owner_sub,
        shared_group_ids=persona.shared_group_ids,
        display_name=persona.name,
    )


def can_see_profile(principal: Principal, persona: Persona) -> bool:
    """Whether ``principal`` sees the profile details of ``persona``."""
    if not persona.profile_hidden:
        return True
    return AccessPolicy.can_manage(principal, persona_target(persona))


def shown_to(principal: Principal, persona: Persona) -> Persona:
    """``persona`` as ``principal`` may see it (redacted when hidden)."""
    return persona if can_see_profile(principal, persona) else persona.redacted()


def ensure_profile_visible(principal: Principal, persona: Persona) -> None:
    """Refuse the detail page and the export of a profile hidden from ``principal``.

    Raises:
        AccessDeniedError: The profile is hidden and ``principal`` cannot
            manage the persona (403; the persona itself stays readable).
    """
    if not can_see_profile(principal, persona):
        raise AccessDeniedError("persona profile is hidden from this reader")

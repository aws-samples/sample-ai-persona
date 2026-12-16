"""
Persona data model for the AI Persona System.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict, field, replace
from datetime import datetime
from typing import List, Dict, Any
import uuid


@dataclass
class Persona:
    """
    Represents an AI persona generated from N1 interview data.
    """

    id: str
    name: str
    age: int
    occupation: str
    background: str
    values: List[str]
    pain_points: List[str]
    goals: List[str]
    created_at: datetime
    updated_at: datetime
    gender: str | None = field(default=None)
    country: str | None = field(default=None)
    city: str | None = field(default=None)
    tags: List[str] = field(default_factory=list)
    generation_log: list[dict[str, str]] | None = field(default=None)
    generation_context: dict[str, Any] | None = field(default=None)
    avatar_path: str | None = field(default=None)
    # Owner and shares. Held read-only and not part of edit writes.
    # owner_sub is the saver; shared_group_ids is written only by ResourceSharing.
    owner_sub: str | None = field(default=None)
    shared_group_ids: frozenset[str] = field(default_factory=frozenset)
    # Share recipients who cannot manage the persona see only the name,
    # occupation, tags and avatar. Written only by PersonaStore.update_profile_hidden.
    profile_hidden: bool = field(default=False)
    # Marks a copy made by redacted(); never stored.
    profile_redacted: bool = field(default=False)

    @classmethod
    def create_new(
        cls,
        name: str,
        age: int,
        occupation: str,
        background: str,
        values: List[str],
        pain_points: List[str],
        goals: List[str],
        gender: str | None = None,
        country: str | None = None,
        city: str | None = None,
        tags: List[str] | None = None,
    ) -> "Persona":
        """
        Create a new Persona instance with auto-generated ID and timestamps.
        """
        now = datetime.now()
        return cls(
            id=str(uuid.uuid4()),
            name=name,
            age=age,
            occupation=occupation,
            background=background,
            values=values,
            pain_points=pain_points,
            goals=goals,
            created_at=now,
            updated_at=now,
            gender=gender,
            country=country,
            city=city,
            tags=tags if tags is not None else [],
        )

    def update(
        self,
        name: str | None = None,
        age: int | None = None,
        occupation: str | None = None,
        background: str | None = None,
        values: List[str] | None = None,
        pain_points: List[str] | None = None,
        goals: List[str] | None = None,
        gender: str | None = None,
        country: str | None = None,
        city: str | None = None,
        tags: List[str] | None = None,
    ) -> "Persona":
        """
        Update persona fields and return a new instance with updated timestamp.

        gender/country/city have three-valued semantics:
        - None: no change (keep the existing value)
        - empty string "": clear the value to None
        - any other string: update to that value
        This lets the edit screen reset an attribute to unset.
        """

        def _resolve_clearable(
            new_value: str | None, current: str | None
        ) -> str | None:
            """None = no change, empty string = clear, anything else = update."""
            if new_value is None:
                return current
            stripped = new_value.strip()
            return stripped if stripped else None

        return Persona(
            id=self.id,
            name=name if name is not None else self.name,
            age=age if age is not None else self.age,
            occupation=occupation if occupation is not None else self.occupation,
            background=background if background is not None else self.background,
            values=values if values is not None else self.values,
            pain_points=pain_points if pain_points is not None else self.pain_points,
            goals=goals if goals is not None else self.goals,
            created_at=self.created_at,
            updated_at=datetime.now(),
            gender=_resolve_clearable(gender, self.gender),
            country=_resolve_clearable(country, self.country),
            city=_resolve_clearable(city, self.city),
            tags=tags if tags is not None else self.tags,
            generation_log=self.generation_log,
            generation_context=self.generation_context,
            avatar_path=self.avatar_path,
            owner_sub=self.owner_sub,
            shared_group_ids=self.shared_group_ids,
            profile_hidden=self.profile_hidden,
        )

    def redacted(self) -> "Persona":
        """
        Return the copy shown to a share recipient of a hidden profile.

        Only the name, occupation, tags and avatar are kept (plus the IDs and
        owner/share columns the screens need). ``age`` is required, so it is
        set to 0 and ``profile_redacted`` tells templates to leave it out.
        """
        return replace(
            self,
            age=0,
            background="",
            values=[],
            pain_points=[],
            goals=[],
            gender=None,
            country=None,
            city=None,
            generation_log=None,
            generation_context=None,
            profile_redacted=True,
        )

    def owned_by(self, owner_sub: str) -> "Persona":
        """Return a new instance owned by ``owner_sub``."""
        return replace(self, owner_sub=owner_sub)

    def with_avatar(self, avatar_path: str | None) -> "Persona":
        """
        Return a new instance with the avatar image path replaced.

        Passing None reverts the persona to the auto-generated avatar.
        """
        return replace(self, avatar_path=avatar_path, updated_at=datetime.now())

    def to_dict(self) -> Dict[str, Any]:
        """
        Convert Persona to dictionary for serialization.
        """
        data = asdict(self)
        data["created_at"] = self.created_at.isoformat()
        data["updated_at"] = self.updated_at.isoformat()
        # Omit None optional fields to save DynamoDB capacity
        for key in (
            "gender",
            "country",
            "city",
            "generation_log",
            "generation_context",
            "avatar_path",
            "owner_sub",
        ):
            if data.get(key) is None:
                data.pop(key, None)
        # Omit empty tags list as well
        if not data.get("tags"):
            data.pop("tags", None)
        # An empty share set is not stored; a set becomes a sorted list
        if self.shared_group_ids:
            data["shared_group_ids"] = sorted(self.shared_group_ids)
        else:
            data.pop("shared_group_ids", None)
        # Stored only when on; the redacted marker is never stored
        if not self.profile_hidden:
            data.pop("profile_hidden", None)
        data.pop("profile_redacted", None)
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Persona":
        """
        Create Persona instance from dictionary.
        """
        parsed = {**data}
        parsed["created_at"] = datetime.fromisoformat(parsed["created_at"])
        parsed["updated_at"] = datetime.fromisoformat(parsed["updated_at"])
        parsed["shared_group_ids"] = frozenset(parsed.get("shared_group_ids") or ())
        parsed["profile_hidden"] = bool(parsed.get("profile_hidden", False))
        parsed.pop("profile_redacted", None)
        return cls(**parsed)

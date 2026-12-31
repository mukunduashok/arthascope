from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from app.api.deps import SessionDep, get_or_404
from app.db.models import Tag
from app.domain import tags

router = APIRouter(prefix="/api/tags", tags=["tags"])


class TagRef(BaseModel):
    id: int
    name: str  # without the "#"


class TagOut(TagRef):
    transactions: int


class TagIn(BaseModel):
    name: str = Field(max_length=200)

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = tags.clean_name(v)
        if not v:
            raise ValueError("Name must not be blank")
        if len(v) > tags.NAME_LENGTH:
            raise ValueError(f"Name must be at most {tags.NAME_LENGTH} characters")
        return v


def _taken(error: tags.NameTakenError) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, f"There is already a tag named #{error}")


@router.get("")
def list_tags(session: SessionDep, owner_id: int | None = None) -> list[TagOut]:
    """Every tag by name with its transaction count (of one person's accounts when `owner_id` is given)."""
    return [
        TagOut(id=tag.id, name=tag.name, transactions=count)
        for tag, count in tags.usage(session, owner_id=owner_id)
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_tag(body: TagIn, session: SessionDep) -> TagRef:
    """A new tag. A leading "#" is dropped and spaces become hyphens; a name that differs from an existing
    tag's only in case is refused (409)."""
    try:
        tag = tags.create(session, body.name)
    except tags.NameTakenError as e:
        raise _taken(e) from None
    session.commit()
    return TagRef(id=tag.id, name=tag.name)


@router.patch("/{tag_id}")
def rename_tag(tag_id: int, body: TagIn, session: SessionDep) -> TagRef:
    """Rename a tag: every transaction carrying it shows the new name. Another tag's name is refused (409)."""
    tag = get_or_404(session, Tag, tag_id, "tag")
    try:
        tags.rename(session, tag, body.name)
    except tags.NameTakenError as e:
        raise _taken(e) from None
    session.commit()
    return TagRef(id=tag.id, name=tag.name)


@router.delete("/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag(tag_id: int, session: SessionDep) -> None:
    """Delete a tag and take it off every transaction (the transactions stay)."""
    tags.remove(session, get_or_404(session, Tag, tag_id, "tag"))
    session.commit()

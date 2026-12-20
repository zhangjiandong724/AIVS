from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.core.skills_store import SkillStore
from app.deps import get_skill_store

router = APIRouter(prefix="/api/v1/skills", tags=["skills"])


class SkillCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=48)
    summary: str = Field(..., min_length=4, max_length=240)
    scope: Literal["video", "image", "audio", "director", "script", "compliance"] = "video"
    category: str = Field(default="商业广告", min_length=2, max_length=32)
    recommended_model: str = Field(default="deepseek-chat", max_length=80)
    body_markdown: str = Field(..., min_length=8, max_length=16000)
    tags: list[str] = Field(default_factory=list, max_length=8)


@router.get("", summary="获取商业影视 Skill 配方列表（支持按作用域、分类与关键字检索）")
def list_skills(
    scope: str | None = Query(default=None),
    category: str | None = Query(default=None),
    q: str | None = Query(default=None),
    store: SkillStore = Depends(get_skill_store),
) -> dict[str, Any]:
    items = store.list_skills(scope=scope, category=category, q=q)
    return {
        "total": len(items),
        "items": items,
    }


@router.post("", status_code=201, summary="创建自定义商业导演/提示词 Skill 配方")
def create_skill(
    payload: SkillCreateRequest,
    store: SkillStore = Depends(get_skill_store),
) -> dict[str, Any]:
    return store.create_skill(
        name=payload.name,
        summary=payload.summary,
        scope=payload.scope,
        category=payload.category,
        recommended_model=payload.recommended_model,
        body_markdown=payload.body_markdown,
        tags=payload.tags,
    )


@router.delete("/{skill_id}", summary="删除自定义 Skill（内置官方商业 Skill 受 403 保护）")
def delete_skill(
    skill_id: str,
    store: SkillStore = Depends(get_skill_store),
) -> dict[str, Any]:
    return store.delete_skill(skill_id)

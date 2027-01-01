import uuid

from fastapi import APIRouter, status
from fastapi_pagination import LimitOffsetPage
from fastapi_pagination.ext.sqlalchemy import apaginate

from app.api.internal.access import CurrentInternalUser
from app.api.internal.schemas import (
    InternalUserResponse,
    UserChangePasswordRequest,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.database import DBSession
from app.logging import logger
from app.services.users import UserService

router = APIRouter()


@router.get("/users/self", tags=["users"])
async def get_current_internal_user(
    current_user: CurrentInternalUser,
) -> InternalUserResponse:
    return InternalUserResponse.model_validate(current_user)


@router.get("/users", tags=["users"])
async def user_list(
    current_user: CurrentInternalUser,
    session: DBSession,
) -> LimitOffsetPage[InternalUserResponse]:
    return await apaginate(session, UserService(session).list_users_query())


@router.post("/users", status_code=status.HTTP_201_CREATED, tags=["users"])
async def user_create(
    current_user: CurrentInternalUser,
    session: DBSession,
    data: UserCreateRequest,
) -> InternalUserResponse:
    user = await UserService(session).create_user(**data.model_dump())
    await session.commit()
    logger.info(
        "internal.user.create actor_id=%s target_user_id=%s is_admin=%s is_active=%s",
        current_user.id,
        user.id,
        user.is_admin,
        user.is_active,
    )
    return InternalUserResponse.model_validate(user)


@router.patch("/users/{user_id}", tags=["users"])
async def user_update(
    current_user: CurrentInternalUser,
    session: DBSession,
    user_id: uuid.UUID,
    data: UserUpdateRequest,
) -> InternalUserResponse:
    changes = data.model_dump(exclude_unset=True)
    user = await UserService(session).update_user(
        user_id, changes, actor_id=current_user.id
    )
    await session.commit()
    logger.info(
        "internal.user.update actor_id=%s target_user_id=%s fields=%s",
        current_user.id,
        user.id,
        sorted(changes.keys()),
    )
    return InternalUserResponse.model_validate(user)


@router.post(
    "/users/{user_id}/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["users"],
)
async def user_change_password(
    current_user: CurrentInternalUser,
    session: DBSession,
    user_id: uuid.UUID,
    data: UserChangePasswordRequest,
) -> None:
    await UserService(session).change_password(user_id, data.password)
    await session.commit()
    logger.info(
        "internal.user.change_password actor_id=%s target_user_id=%s",
        current_user.id,
        user_id,
    )


@router.delete(
    "/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["users"]
)
async def user_delete(
    current_user: CurrentInternalUser,
    session: DBSession,
    user_id: uuid.UUID,
) -> None:
    await UserService(session).delete_user(user_id, actor_id=current_user.id)
    await session.commit()
    logger.info(
        "internal.user.delete actor_id=%s target_user_id=%s",
        current_user.id,
        user_id,
    )

from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from app.core.roles import is_admin

from app.api.dependencies.connections import get_connection
from app.api.middleware.auth_middleware import auth_middleware, auth_middleware_optional
from app.models.community_model import CommunityModel, can_view_content
from app.models.user_model import UserModel
from app.services.audit_service import AuditService
from app.schemas.community import (
    CommunityListResponse,
    CommunityResponse,
    CommentResponse,
    CreateCommentRequest,
    CreatePostRequest,
    EditCommentRequest,
    EditPostRequest,
    PostDetailsWithReplies,
    PostListResponse,
    CommunitySortOption,
    PostSortOption,
)

router = APIRouter(prefix="/community", tags=["Community"])


# Helper to check admin
def _is_admin(user: dict) -> bool:
    return is_admin(user)


async def _author(conn, target_type: str, target_id: str):
    table, key = ("forum_posts", "post_id") if target_type == "post" else ("comments", "comment_id")
    return await conn.fetchval(f"SELECT user_id FROM {table} WHERE {key} = $1", target_id)


async def _log_team_change(conn, user: dict, target_type: str, target_id: str, change: str,
                           author_id, details: Optional[dict] = None) -> None:
    """An admin editing or deleting someone else's post or reply is recorded in the audit log."""
    if author_id and str(author_id) != str(user["id"]):
        await AuditService(conn).log_action(
            user_id=str(user["id"]),
            action=f"moderation.{target_type}_{change}",
            target_type=target_type,
            target_id=target_id,
            metadata={"author_id": str(author_id), **(details or {})},
        )


_POST_NOT_FOUND = {
    "success": False,
    "error": {"code": "NOT_FOUND", "message": "Post not found"},
}


async def _visible_post(model: CommunityModel, post_id: UUID, current_user: Optional[dict]) -> dict:
    """The post, if this viewer may see it (held and flagged posts only show to their author and admins)."""
    user_id = current_user["id"] if current_user else None
    post = await model.get_post_details(str(post_id), user_id=user_id)
    if not post or not can_view_content(post, current_user):
        raise HTTPException(status_code=404, detail=_POST_NOT_FOUND)
    return post


# ======================================================================
# COMMUNITIES (public)
# ======================================================================

# ----------------------------------------------------------------------
# 1. LIST COMMUNITIES
# ----------------------------------------------------------------------
@router.get("/", response_model=CommunityListResponse)
async def list_communities(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    type: Optional[str] = Query(None, description="Filter by community type"),
    sort: CommunitySortOption = Query(
        CommunitySortOption.most_members, description="Sort communities"
    ),
    conn=Depends(get_connection),
):
    """List all active communities. Public endpoint."""
    model = CommunityModel(conn)
    result = await model.list_active_communities(
        page=page,
        limit=limit,
        community_type=type,
        sort=sort.value,
    )
    return result





# ======================================================================
# GLOBAL FEED
# ======================================================================

# ----------------------------------------------------------------------
# 2. GLOBAL FEED (cross-community)
# ----------------------------------------------------------------------
@router.get("/feed", response_model=PostListResponse)
async def global_feed(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    category: Optional[str] = Query(None, description="Community name or ID"),
    sort: PostSortOption = Query(PostSortOption.recent, description="Sort posts"),
    conn=Depends(get_connection),
    current_user: Optional[dict] = Depends(auth_middleware_optional),
):
    """Global post feed across all communities. Public endpoint with optional auth."""
    model = CommunityModel(conn)
    user_id = current_user["id"] if current_user else None
    result = await model.list_forum_posts(
        user_id=user_id,
        page=page,
        limit=limit,
        category=category,
        sort=sort.value,
    )
    return result


# ----------------------------------------------------------------------
# 1b. GET SINGLE COMMUNITY
# ----------------------------------------------------------------------
@router.get("/{community_id}", response_model=CommunityResponse)
async def get_community(
    community_id: UUID,
    conn=Depends(get_connection),
):
    """Get a single community by ID. Public endpoint."""
    model = CommunityModel(conn)
    community = await model.get_community_by_id(str(community_id))
    if not community:
        raise HTTPException(
            status_code=404,
            detail={
                "success": False,
                "error": {
                    "code": "NOT_FOUND",
                    "message": "Community not found",
                },
            },
        )
    return community


# ======================================================================
# COMMUNITY-SCOPED RESOURCES — /{community_id}/...
# ======================================================================

# ----------------------------------------------------------------------
# 3. LIST POSTS IN COMMUNITY
# ----------------------------------------------------------------------
@router.get("/{community_id}/posts", response_model=PostListResponse)
async def list_community_posts(
    community_id: UUID,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    sort: PostSortOption = Query(PostSortOption.recent, description="Sort posts"),
    conn=Depends(get_connection),
    current_user: Optional[dict] = Depends(auth_middleware_optional),
):
    """List posts for a specific community. Public endpoint with optional auth."""
    model = CommunityModel(conn)
    user_id = current_user["id"] if current_user else None
    result = await model.list_forum_posts(
        user_id=user_id,
        page=page,
        limit=limit,
        category=str(community_id),
        sort=sort.value,
    )
    return result


# ----------------------------------------------------------------------
# 4. CREATE POST IN COMMUNITY
# ----------------------------------------------------------------------
@router.post("/{community_id}/posts", status_code=status.HTTP_201_CREATED)
async def create_post(
    community_id: UUID,
    request: CreatePostRequest,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Create a new forum post in a community. Auth required."""
    model = CommunityModel(conn)
    try:
        payload = request.model_dump()
        payload["community_id"] = community_id
        post = await model.create_post(
            user_id=current_user["id"],
            payload=payload,
        )
        return {"success": True, "data": post}
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error": {
                    "code": "INVALID_REQUEST",
                    "message": str(e),
                },
            },
        )


# ----------------------------------------------------------------------
# 5. GET POST DETAILS
# ----------------------------------------------------------------------
@router.get("/{community_id}/posts/{post_id}", response_model=PostDetailsWithReplies)
async def get_post(
    community_id: UUID,
    post_id: UUID,
    conn=Depends(get_connection),
    current_user: Optional[dict] = Depends(auth_middleware_optional),
):
    """Get post details with replies. Public endpoint with optional auth."""
    model = CommunityModel(conn)

    user_id = current_user["id"] if current_user else None
    post = await _visible_post(model, post_id, current_user)

    # Increment views
    await model.increment_post_views(str(post_id))

    comments = await model.get_post_comments(
        str(post_id), user_id=user_id, is_admin=bool(current_user and _is_admin(current_user))
    )

    return {"post": post, "replies": comments}


# ----------------------------------------------------------------------
# 6. EDIT POST
# ----------------------------------------------------------------------
@router.patch("/{community_id}/posts/{post_id}")
async def edit_post(
    community_id: UUID,
    post_id: UUID,
    request: EditPostRequest,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Edit a post. Only author or admin. Auth required."""
    model = CommunityModel(conn)
    updates = request.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error": {
                    "code": "INVALID_REQUEST",
                    "message": "No updates provided",
                },
            },
        )
    author_id = await _author(conn, "post", str(post_id)) if _is_admin(current_user) else None
    try:
        post = await model.edit_post(
            post_id=str(post_id),
            user_id=current_user["id"],
            payload=updates,
            is_admin=_is_admin(current_user),
        )
        if not post:
            raise HTTPException(
                status_code=404,
                detail={
                    "success": False,
                    "error": {"code": "NOT_FOUND", "message": "Post not found"},
                },
            )
        await _log_team_change(conn, current_user, "post", str(post_id), "edited", author_id,
                               {"fields": sorted(updates)})
        return {"success": True, "data": post}
    except PermissionError as e:
        raise HTTPException(
            status_code=403,
            detail={
                "success": False,
                "error": {"code": "FORBIDDEN", "message": str(e)},
            },
        )


# ----------------------------------------------------------------------
# 7. DELETE POST
# ----------------------------------------------------------------------
@router.delete("/{community_id}/posts/{post_id}", status_code=status.HTTP_200_OK)
async def delete_post(
    community_id: UUID,
    post_id: UUID,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Soft delete a post. Only author or admin. Auth required."""
    model = CommunityModel(conn)
    author_id = await _author(conn, "post", str(post_id)) if _is_admin(current_user) else None
    try:
        deleted = await model.soft_delete_post(
            post_id=str(post_id),
            user_id=current_user["id"],
            is_admin=_is_admin(current_user),
        )
        if not deleted:
            raise HTTPException(
                status_code=404,
                detail={
                    "success": False,
                    "error": {"code": "NOT_FOUND", "message": "Post not found"},
                },
            )
        await _log_team_change(conn, current_user, "post", str(post_id), "deleted", author_id)
        return {"success": True, "message": "Post deleted"}
    except PermissionError as e:
        raise HTTPException(
            status_code=403,
            detail={
                "success": False,
                "error": {"code": "FORBIDDEN", "message": str(e)},
            },
        )


# ----------------------------------------------------------------------
# 8a. REPLY TO POST
# ----------------------------------------------------------------------
@router.post(
    "/{community_id}/posts/{post_id}/replies",
    response_model=CommentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def reply_to_post(
    community_id: UUID,
    post_id: UUID,
    request: CreateCommentRequest,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Reply to a post. Auth required."""
    model = CommunityModel(conn)
    from app.services.notification_service import NotificationService
    from app.schemas.notification import NotificationType

    await _visible_post(model, post_id, current_user)

    try:
        comment = await model.create_comment(
            post_id=str(post_id),
            user_id=current_user["id"],
            content=request.content,
            parent_comment_id=str(request.parent_comment_id)
            if request.parent_comment_id
            else None,
        )

        # TRIGGER NOTIFICATION: COMMUNITY_REPLY (not for a reply held for review)
        try:
            post = await model.get_post_details(str(post_id))
            if comment["moderation_status"] == "approved" and post and post["user_id"] != current_user["id"]:
                notif_service = NotificationService(conn)
                await notif_service.notify_user(
                    user_id=post["user_id"],
                    notif_type=NotificationType.COMMUNITY_REPLY,
                    data={
                        "replier_name": await UserModel(conn).get_display_name(current_user["id"]),
                        "post_title": post["title"],
                        "link": f"/community/{community_id}/posts/{post_id}"
                    }
                )
        except Exception as e:
            # Notifications shouldn't break the original action
            pass

        return comment
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error": {"code": "INVALID_REQUEST", "message": str(e)},
            },
        )


# ----------------------------------------------------------------------
# 8b. EDIT REPLY
# ----------------------------------------------------------------------
@router.patch("/{community_id}/replies/{comment_id}", response_model=CommentResponse)
async def edit_reply(
    community_id: UUID,
    comment_id: UUID,
    request: EditCommentRequest,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Edit a reply/comment. Only author or admin. Auth required."""
    model = CommunityModel(conn)
    author_id = await _author(conn, "comment", str(comment_id)) if _is_admin(current_user) else None
    try:
        comment = await model.edit_comment(
            comment_id=str(comment_id),
            user_id=current_user["id"],
            content=request.content,
            is_admin=_is_admin(current_user),
        )
        if not comment:
            raise HTTPException(
                status_code=404,
                detail={
                    "success": False,
                    "error": {"code": "NOT_FOUND", "message": "Comment not found"},
                },
            )
        await _log_team_change(conn, current_user, "comment", str(comment_id), "edited", author_id)
        return comment
    except PermissionError as e:
        raise HTTPException(
            status_code=403,
            detail={
                "success": False,
                "error": {"code": "FORBIDDEN", "message": str(e)},
            },
        )


# ----------------------------------------------------------------------
# 8c. DELETE REPLY
# ----------------------------------------------------------------------
@router.delete("/{community_id}/replies/{comment_id}", status_code=status.HTTP_200_OK)
async def delete_reply(
    community_id: UUID,
    comment_id: UUID,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Soft delete a reply/comment. Only author or admin. Auth required."""
    model = CommunityModel(conn)
    author_id = await _author(conn, "comment", str(comment_id)) if _is_admin(current_user) else None
    try:
        deleted = await model.soft_delete_comment(
            comment_id=str(comment_id),
            user_id=current_user["id"],
            is_admin=_is_admin(current_user),
        )
        if not deleted:
            raise HTTPException(
                status_code=404,
                detail={
                    "success": False,
                    "error": {"code": "NOT_FOUND", "message": "Comment not found"},
                },
            )
        await _log_team_change(conn, current_user, "comment", str(comment_id), "deleted", author_id)
        return {"success": True, "message": "Comment deleted"}
    except PermissionError as e:
        raise HTTPException(
            status_code=403,
            detail={
                "success": False,
                "error": {"code": "FORBIDDEN", "message": str(e)},
            },
        )


# ----------------------------------------------------------------------
# 8d. GET POST REPLIES
# ----------------------------------------------------------------------
@router.get("/{community_id}/posts/{post_id}/replies", response_model=List[CommentResponse])
async def get_post_replies(
    community_id: UUID,
    post_id: UUID,
    conn=Depends(get_connection),
    current_user: Optional[dict] = Depends(auth_middleware_optional),
):
    """Get all replies for a post. Public endpoint with optional auth."""
    model = CommunityModel(conn)
    user_id = current_user["id"] if current_user else None
    await _visible_post(model, post_id, current_user)
    comments = await model.get_post_comments(
        str(post_id), user_id=user_id, is_admin=bool(current_user and _is_admin(current_user))
    )
    return comments


# ----------------------------------------------------------------------
# 9a. LIKE POST
# ----------------------------------------------------------------------
@router.post("/{community_id}/posts/{post_id}/like")
async def like_post(
    community_id: UUID,
    post_id: UUID,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Like a post. Auth required."""
    model = CommunityModel(conn)
    from app.services.notification_service import NotificationService
    from app.schemas.notification import NotificationType

    try:
        result = await model.like_post(str(post_id), current_user["id"])

        # TRIGGER NOTIFICATION: COMMUNITY_LIKE
        try:
            post = await model.get_post_details(str(post_id))
            if post and post["user_id"] != current_user["id"]:
                 notif_service = NotificationService(conn)
                 await notif_service.notify_user(
                     user_id=post["user_id"],
                     notif_type=NotificationType.COMMUNITY_LIKE,
                     data={
                         "user_name": await UserModel(conn).get_display_name(current_user["id"]),
                         "link": f"/community/{community_id}/posts/{post_id}"
                     }
                 )
        except:
            pass

        return {"success": True, "data": result}
    except ValueError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "success": False,
                "error": {"code": "NOT_FOUND", "message": str(e)},
            },
        )


@router.post("/{community_id}/posts/{post_id}/unlike")
async def unlike_post(
    community_id: UUID,
    post_id: UUID,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Unlike a post. Auth required."""
    model = CommunityModel(conn)
    try:
        result = await model.unlike_post(str(post_id), current_user["id"])
        return {"success": True, "data": result}
    except ValueError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "success": False,
                "error": {"code": "NOT_FOUND", "message": str(e)},
            },
        )


# ----------------------------------------------------------------------
# 9b. LIKE REPLY
# ----------------------------------------------------------------------
@router.post("/{community_id}/replies/{comment_id}/like")
async def like_reply(
    community_id: UUID,
    comment_id: UUID,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Like a reply/comment. Auth required."""
    model = CommunityModel(conn)
    from app.services.notification_service import NotificationService
    from app.schemas.notification import NotificationType

    try:
        result = await model.like_comment(str(comment_id), current_user["id"])

        # TRIGGER NOTIFICATION: COMMUNITY_LIKE for reply
        try:
             # Need author of comment
             comment_sql = "SELECT user_id, post_id FROM comments WHERE comment_id = $1"
             row = await conn.fetchrow(comment_sql, str(comment_id))
             if row and row["user_id"] != current_user["id"]:
                  notif_service = NotificationService(conn)
                  await notif_service.notify_user(
                      user_id=row["user_id"],
                      notif_type=NotificationType.COMMUNITY_LIKE,
                      data={
                          "user_name": await UserModel(conn).get_display_name(current_user["id"]),
                          "link": f"/community/{community_id}/posts/{row['post_id']}"
                      }
                  )
        except:
             pass

        return {"success": True, "data": result}
    except ValueError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "success": False,
                "error": {"code": "NOT_FOUND", "message": str(e)},
            },
        )


@router.post("/{community_id}/replies/{comment_id}/unlike")
async def unlike_reply(
    community_id: UUID,
    comment_id: UUID,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Unlike a reply/comment. Auth required."""
    model = CommunityModel(conn)
    try:
        result = await model.unlike_comment(str(comment_id), current_user["id"])
        return {"success": True, "data": result}
    except ValueError as e:
        raise HTTPException(
            status_code=404,
            detail={
                "success": False,
                "error": {"code": "NOT_FOUND", "message": str(e)},
            },
        )



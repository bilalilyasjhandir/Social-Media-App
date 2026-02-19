import os
import json
from datetime import datetime
from typing import Optional
from pathlib import Path

from fastapi import FastAPI, Request, HTTPException, UploadFile, File, Form, Depends
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from supabase import create_client, Client
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Supabase Feed App")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

templates = Jinja2Templates(directory="templates")

# supabase client setup

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "")

def get_supabase() -> Client:
    """public client with rls"""
    return create_client(SUPABASE_URL, SUPABASE_ANON_KEY)

def get_admin_supabase() -> Client:
    """admin client, bypasses rls"""
    return create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)

def get_user_client(access_token: str) -> Client:
    """client for a specific user"""
    client = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)
    client.auth.set_session(access_token, "")
    return client

# routes - pages

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request,
        "supabase_url": SUPABASE_URL,
        "supabase_anon_key": SUPABASE_ANON_KEY,
    })

# routes - auth stuff

@app.post("/api/auth/signup")
async def signup(data: dict):
    """email/password signup with supabase"""
    sb = get_supabase()
    try:
        result = sb.auth.sign_up({
            "email": data["email"],
            "password": data["password"],
            "options": {"data": {"username": data.get("username", data["email"].split("@")[0])}}
        })
        if result.user:
            # Create profile entry
            admin = get_admin_supabase()
            admin.table("profiles").upsert({
                "id": result.user.id,
                "username": data.get("username", data["email"].split("@")[0]),
                "email": data["email"],
            }).execute()
            return {"success": True, "message": "Check your email to confirm signup!",
                    "user_id": result.user.id}
        return {"success": False, "message": "Signup failed"}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/api/auth/login")
async def login(data: dict):
    """login and get session tokens"""
    sb = get_supabase()
    try:
        result = sb.auth.sign_in_with_password({
            "email": data["email"],
            "password": data["password"]
        })
        if result.session:
            return {
                "success": True,
                "access_token": result.session.access_token,
                "refresh_token": result.session.refresh_token,
                "user": {
                    "id": result.user.id,
                    "email": result.user.email,
                    "username": result.user.user_metadata.get("username", "")
                }
            }
        return {"success": False, "message": "Invalid credentials"}
    except Exception as e:
        raise HTTPException(401, str(e))

@app.post("/api/auth/logout")
async def logout(request: Request):
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    sb = get_user_client(token)
    sb.auth.sign_out()
    return {"success": True}

@app.get("/api/auth/user")
async def get_current_user(request: Request):
    """get current user from token"""
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    if not token:
        raise HTTPException(401, "No token")
    sb = get_user_client(token)
    try:
        user = sb.auth.get_user(token)
        if user and user.user:
            profile = get_admin_supabase().table("profiles")\
                .select("*").eq("id", user.user.id).single().execute()
            return {"user": {
                "id": user.user.id,
                "email": user.user.email,
                "username": user.user.user_metadata.get("username", ""),
                "avatar_url": profile.data.get("avatar_url") if profile.data else None,
            }}
    except Exception as e:
        raise HTTPException(401, str(e))

# routes - storage for profile pics

@app.post("/api/profile/avatar")
async def upload_avatar(
    request: Request,
    file: UploadFile = File(...)
):
    """upload avatar to storage"""
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    sb = get_user_client(token)

    try:
        user = sb.auth.get_user(token)
        user_id = user.user.id

        content = await file.read()
        ext = file.filename.split(".")[-1] if "." in file.filename else "jpg"
        path = f"avatars/{user_id}.{ext}"

        admin = get_admin_supabase()
        # try to remove old avatar first
        try:
            admin.storage.from_("avatars").remove([path])
        except:
            pass

        admin.storage.from_("avatars").upload(
            path=path,
            file=content,
            file_options={"content-type": file.content_type or "image/jpeg"}
        )

        # get the url for the uploaded file
        public_url = admin.storage.from_("avatars").get_public_url(path)

        # update profile with new avatar url
        admin.table("profiles").update({"avatar_url": public_url})\
            .eq("id", user_id).execute()

        return {"success": True, "avatar_url": public_url}
    except Exception as e:
        raise HTTPException(400, str(e))

# routes - posts

@app.get("/api/posts")
async def get_posts(request: Request, limit: int = 20, offset: int = 0):
    """get posts for the feed"""
    admin = get_admin_supabase()
    try:
        result = admin.table("posts")\
            .select("*, profiles(username, avatar_url), votes(vote_type), comments(count)")\
            .order("created_at", desc=True)\
            .range(offset, offset + limit - 1)\
            .execute()

        # check if logged in user voted on any posts
        token = request.headers.get("Authorization", "").replace("Bearer ", "")
        user_votes = {}
        if token:
            try:
                user = get_user_client(token).auth.get_user(token)
                if user and user.user:
                    votes = admin.table("votes")\
                        .select("post_id, vote_type")\
                        .eq("user_id", user.user.id)\
                        .execute()
                    user_votes = {v["post_id"]: v["vote_type"] for v in votes.data}
            except:
                pass

        posts = []
        for p in result.data:
            # count upvotes and downvotes
            votes = p.get("votes", [])
            upvote_count = sum(1 for v in votes if v.get("vote_type") == 1)
            downvote_count = sum(1 for v in votes if v.get("vote_type") == -1)
            
            posts.append({
                **p,
                "upvote_count": upvote_count,
                "downvote_count": downvote_count,
                "comment_count": p["comments"][0]["count"] if p.get("comments") else 0,
                "user_vote": user_votes.get(p["id"], 0),
            })

        return {"posts": posts}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/api/posts")
async def create_post(
    request: Request,
    content: str = Form(...),
    image: Optional[UploadFile] = File(None)
):
    """create a new post with optional image"""
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    sb = get_user_client(token)

    try:
        user = sb.auth.get_user(token)
        user_id = user.user.id

        image_url = None
        if image and image.filename:
            img_data = await image.read()
            ext = image.filename.split(".")[-1] if "." in image.filename else "jpg"
            path = f"posts/{user_id}/{datetime.utcnow().timestamp()}.{ext}"

            admin = get_admin_supabase()
            admin.storage.from_("post-images").upload(
                path=path,
                file=img_data,
                file_options={"content-type": image.content_type or "image/jpeg"}
            )
            image_url = admin.storage.from_("post-images").get_public_url(path)

        result = get_admin_supabase().table("posts").insert({
            "user_id": user_id,
            "content": content,
            "image_url": image_url,
        }).execute()

        return {"success": True, "post": result.data[0]}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.delete("/api/posts/{post_id}")
async def delete_post(post_id: str, request: Request):
    """delete your own post"""
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    try:
        user = get_user_client(token).auth.get_user(token)
        admin = get_admin_supabase()
        admin.table("posts").delete()\
            .eq("id", post_id).eq("user_id", user.user.id).execute()
        return {"success": True}
    except Exception as e:
        raise HTTPException(400, str(e))

# routes - voting

@app.post("/api/posts/{post_id}/vote")
async def vote_on_post(post_id: str, request: Request, data: dict):
    """upvote or downvote a post"""
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    try:
        user = get_user_client(token).auth.get_user(token)
        user_id = user.user.id
        admin = get_admin_supabase()
        
        vote_type = data.get("vote_type", 0)
        
        # check if user already voted
        existing = admin.table("votes")\
            .select("id, vote_type").eq("post_id", post_id).eq("user_id", user_id).execute()

        if vote_type == 0:
            # remove vote
            if existing.data:
                admin.table("votes").delete()\
                    .eq("post_id", post_id).eq("user_id", user_id).execute()
        elif existing.data:
            # update existing vote
            admin.table("votes").update({"vote_type": vote_type})\
                .eq("post_id", post_id).eq("user_id", user_id).execute()
        else:
            # new vote
            admin.table("votes").insert({
                "post_id": post_id,
                "user_id": user_id,
                "vote_type": vote_type
            }).execute()

        # get updated vote counts
        votes = admin.table("votes").select("vote_type").eq("post_id", post_id).execute()
        upvote_count = sum(1 for v in votes.data if v["vote_type"] == 1)
        downvote_count = sum(1 for v in votes.data if v["vote_type"] == -1)

        return {
            "success": True,
            "user_vote": vote_type,
            "upvote_count": upvote_count,
            "downvote_count": downvote_count
        }
    except Exception as e:
        raise HTTPException(400, str(e))

# routes - comments

@app.get("/api/posts/{post_id}/comments")
async def get_comments(post_id: str):
    """get comments for a post"""
    admin = get_admin_supabase()
    try:
        result = admin.table("comments")\
            .select("*, profiles(username, avatar_url)")\
            .eq("post_id", post_id)\
            .order("created_at", desc=False)\
            .execute()
        return {"comments": result.data}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/api/posts/{post_id}/comments")
async def add_comment(post_id: str, request: Request, data: dict):
    """add a comment to a post"""
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    try:
        user = get_user_client(token).auth.get_user(token)
        user_id = user.user.id

        admin = get_admin_supabase()
        result = admin.table("comments").insert({
            "post_id": post_id,
            "user_id": user_id,
            "content": data["content"]
        }).execute()

        # get comment with profile info
        comment = admin.table("comments")\
            .select("*, profiles(username, avatar_url)")\
            .eq("id", result.data[0]["id"])\
            .single().execute()

        return {"success": True, "comment": comment.data}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.delete("/api/comments/{comment_id}")
async def delete_comment(comment_id: str, request: Request):
    """delete your own comment"""
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    try:
        user = get_user_client(token).auth.get_user(token)
        admin = get_admin_supabase()
        admin.table("comments").delete()\
            .eq("id", comment_id).eq("user_id", user.user.id).execute()
        return {"success": True}
    except Exception as e:
        raise HTTPException(400, str(e))

# routes - user profiles

@app.get("/api/profile/{user_id}")
async def get_profile(user_id: str):
    admin = get_admin_supabase()
    try:
        profile = admin.table("profiles").select("*").eq("id", user_id).single().execute()
        posts = admin.table("posts").select("count").eq("user_id", user_id).execute()
        return {
            "profile": profile.data,
            "post_count": len(admin.table("posts").select("id").eq("user_id", user_id).execute().data)
        }
    except Exception as e:
        raise HTTPException(404, str(e))

# routes - config

@app.get("/api/config")
async def get_config():
    """get supabase config for frontend"""
    return {
        "supabase_url": SUPABASE_URL,
        "supabase_anon_key": SUPABASE_ANON_KEY,
    }

# run the app

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
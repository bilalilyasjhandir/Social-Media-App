# 🌐 Pulse — Supabase Social Feed App

A full-featured social media feed app built with **Python (FastAPI)** + **Supabase**, 
demonstrating every major Supabase feature in a real-world context.

---

## 🚀 Features Demonstrated

| Supabase Feature | Where Used |
|---|---|
| **Auth** (email/password) | Sign up, login, session tokens |
| **PostgreSQL** | Posts, profiles, likes, comments tables |
| **Row Level Security** | Users can only edit/delete their own data; one-like-per-user enforced at DB level |
| **Realtime subscriptions** | Feed updates live when anyone posts, likes, or comments |
| **Storage buckets** | Avatar images → `avatars/` bucket; Post images → `post-images/` bucket |

---

## 🛠 Setup Guide

### Step 1 — Create a Supabase Project

1. Go to [supabase.com](https://supabase.com) and create a free account
2. Create a new project (choose a region close to you)
3. Wait for it to initialize (~1 min)

### Step 2 — Run the Database Schema

1. Go to **SQL Editor** in your Supabase dashboard
2. Open the file `schema.sql` from this project
3. Paste and run the entire contents
4. This creates: `profiles`, `posts`, `likes`, `comments` tables + RLS policies + triggers + storage buckets

### Step 3 — Get Your API Keys

In the Supabase dashboard go to: **Settings → API**

Copy:
- **Project URL** → `SUPABASE_URL`
- **anon/public** key → `SUPABASE_ANON_KEY`  
- **service_role** key → `SUPABASE_SERVICE_KEY` ⚠️ Keep secret!

### Step 4 — Configure Environment

```bash
cp .env.example .env
# Edit .env and paste your keys
```

### Step 5 — Install & Run

```bash
# Create virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate      # macOS/Linux
# or: venv\Scripts\activate   # Windows

# Install dependencies
pip install -r requirements.txt

# Start the server
python main.py
```

Then open: **http://localhost:8000**

---

## 📁 Project Structure

```
supabase-feed/
├── main.py           # FastAPI app — all API routes
├── schema.sql        # Supabase DB schema (run once in SQL Editor)
├── requirements.txt  # Python dependencies
├── .env.example      # Environment variable template
├── .env              # Your actual keys (git-ignored!)
└── templates/
    └── index.html    # Single-page frontend + Supabase realtime client
```

---

## 🔌 API Reference

### Auth
| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/auth/signup` | Create account |
| POST | `/api/auth/login` | Login, returns JWT |
| POST | `/api/auth/logout` | Invalidate session |
| GET | `/api/auth/user` | Get current user |

### Posts
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/posts` | Get feed (paginated) |
| POST | `/api/posts` | Create post (text + image) |
| DELETE | `/api/posts/{id}` | Delete own post (RLS enforced) |

### Likes
| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/posts/{id}/like` | Toggle like (UNIQUE constraint prevents duplicates) |

### Comments
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/posts/{id}/comments` | Get post comments |
| POST | `/api/posts/{id}/comments` | Add comment (triggers realtime) |

### Profile
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/profile/{user_id}` | Get public profile |
| POST | `/api/profile/avatar` | Upload avatar to Storage |

---

## 🛡 Row Level Security (RLS) — Key Concepts

The schema demonstrates RLS with these rules:

```sql
-- Anyone can READ posts
CREATE POLICY "posts_read_all" ON public.posts 
  FOR SELECT USING (true);

-- Only authenticated users can INSERT (and only as themselves)
CREATE POLICY "posts_insert_auth" ON public.posts 
  FOR INSERT WITH CHECK (auth.uid() = user_id);

-- Only the author can DELETE their own post
CREATE POLICY "posts_delete_own" ON public.posts 
  FOR DELETE USING (auth.uid() = user_id);

-- One like per user — enforced at the DB constraint level too!
UNIQUE(post_id, user_id)
```

---

## ⚡ Realtime — How It Works

The frontend connects to Supabase's Realtime WebSocket and subscribes to changes:

```javascript
supabase.channel('feed-changes')
  .on('postgres_changes', { event: 'INSERT', table: 'posts' }, handler)
  .on('postgres_changes', { event: 'INSERT', table: 'likes' }, handler)  
  .on('postgres_changes', { event: 'INSERT', table: 'comments' }, handler)
  .subscribe()
```

When **any user** creates a post, likes a post, or adds a comment, all connected clients receive the event instantly and update the UI — no polling needed.

---

## 🖼 Storage — Bucket Setup

Two storage buckets are created by `schema.sql`:
- `avatars` — public bucket for profile pictures
- `post-images` — public bucket for post images

Storage RLS policies ensure users can only upload to their own folder:
```sql
-- Users can only upload avatars under their own user ID path
WITH CHECK (auth.uid()::text = (storage.foldername(name))[1])
```

---

## 🔒 Security Notes

- **Never** commit `.env` to git
- `SUPABASE_SERVICE_KEY` bypasses all RLS — only use server-side (FastAPI)
- `SUPABASE_ANON_KEY` is safe for the frontend (exposed in browser, but RLS protects data)
- Email confirmation is enabled by default in Supabase — you may want to disable it in Auth settings for local testing

---

## 🧪 Disable Email Confirmation (for testing)

In Supabase dashboard: **Authentication → Settings → Email Auth → Disable "Confirm email"**

This lets you sign up and log in instantly without checking email.

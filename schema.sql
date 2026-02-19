-- extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
-- profiles table
-- mirrors auth.users with extra profile data
CREATE TABLE IF NOT EXISTS public.profiles (
    id          UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    username    TEXT UNIQUE NOT NULL,
    email       TEXT,
    avatar_url  TEXT,
    bio         TEXT,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);
-- auto-create profile on user signup
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER AS $$
BEGIN
    INSERT INTO public.profiles (id, username, email)
    VALUES (
        NEW.id,
        COALESCE(NEW.raw_user_meta_data->>'username', split_part(NEW.email, '@', 1)),
        NEW.email
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();
-- posts table
CREATE TABLE IF NOT EXISTS public.posts (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id     UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    content     TEXT NOT NULL CHECK (char_length(content) BETWEEN 1 AND 2000),
    image_url   TEXT,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    updated_at  TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS posts_user_id_idx ON public.posts(user_id);
CREATE INDEX IF NOT EXISTS posts_created_at_idx ON public.posts(created_at DESC);
-- votes table
-- unique constraint prevents duplicate votes (one vote per user per post, supports upvote/downvote)
CREATE TABLE IF NOT EXISTS public.votes (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    post_id     UUID NOT NULL REFERENCES public.posts(id) ON DELETE CASCADE,
    user_id     UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    vote_type   INTEGER NOT NULL CHECK (vote_type IN (-1, 1)),  -- 1 for upvote, -1 for downvote
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    updated_at  TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(post_id, user_id)  -- this enforces "one vote per user per post"
);
CREATE INDEX IF NOT EXISTS votes_post_id_idx ON public.votes(post_id);
CREATE INDEX IF NOT EXISTS votes_user_id_idx ON public.votes(user_id);
-- comments table
CREATE TABLE IF NOT EXISTS public.comments (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    post_id     UUID NOT NULL REFERENCES public.posts(id) ON DELETE CASCADE,
    user_id     UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    content     TEXT NOT NULL CHECK (char_length(content) BETWEEN 1 AND 500),
    created_at  TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS comments_post_id_idx ON public.comments(post_id);
-- row level security
-- enable rls on all tables
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.posts    ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.votes    ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.comments ENABLE ROW LEVEL SECURITY;
-- profiles: anyone can read, only owner can update
DROP POLICY IF EXISTS "profiles_read_all" ON public.profiles;
CREATE POLICY "profiles_read_all"   ON public.profiles FOR SELECT USING (true);
DROP POLICY IF EXISTS "profiles_insert_own" ON public.profiles;
CREATE POLICY "profiles_insert_own" ON public.profiles FOR INSERT WITH CHECK (auth.uid() = id);
DROP POLICY IF EXISTS "profiles_update_own" ON public.profiles;
CREATE POLICY "profiles_update_own" ON public.profiles FOR UPDATE USING (auth.uid() = id);
DROP POLICY IF EXISTS "profiles_delete_own" ON public.profiles;
CREATE POLICY "profiles_delete_own" ON public.profiles FOR DELETE USING (auth.uid() = id);
-- posts: anyone can read, auth users can insert, only owner can delete/update
DROP POLICY IF EXISTS "posts_read_all" ON public.posts;
CREATE POLICY "posts_read_all"      ON public.posts FOR SELECT USING (true);
DROP POLICY IF EXISTS "posts_insert_auth" ON public.posts;
CREATE POLICY "posts_insert_auth"   ON public.posts FOR INSERT WITH CHECK (auth.uid() = user_id);
DROP POLICY IF EXISTS "posts_update_own" ON public.posts;
CREATE POLICY "posts_update_own"    ON public.posts FOR UPDATE USING (auth.uid() = user_id);
DROP POLICY IF EXISTS "posts_delete_own" ON public.posts;
CREATE POLICY "posts_delete_own"    ON public.posts FOR DELETE USING (auth.uid() = user_id);
-- votes: anyone can read, auth users can insert their own, only owner can delete
-- the unique(post_id, user_id) constraint enforces one-vote-per-user at db level
DROP POLICY IF EXISTS "votes_read_all" ON public.votes;
CREATE POLICY "votes_read_all"      ON public.votes FOR SELECT USING (true);
DROP POLICY IF EXISTS "votes_insert_auth" ON public.votes;
CREATE POLICY "votes_insert_auth"   ON public.votes FOR INSERT WITH CHECK (auth.uid() = user_id);
DROP POLICY IF EXISTS "votes_update_own" ON public.votes;
CREATE POLICY "votes_update_own"    ON public.votes FOR UPDATE USING (auth.uid() = user_id);
DROP POLICY IF EXISTS "votes_delete_own" ON public.votes;
CREATE POLICY "votes_delete_own"    ON public.votes FOR DELETE USING (auth.uid() = user_id);
-- comments: anyone can read, auth users can insert, only owner can delete
DROP POLICY IF EXISTS "comments_read_all" ON public.comments;
CREATE POLICY "comments_read_all"   ON public.comments FOR SELECT USING (true);
DROP POLICY IF EXISTS "comments_insert_auth" ON public.comments;
CREATE POLICY "comments_insert_auth" ON public.comments FOR INSERT WITH CHECK (auth.uid() = user_id);
DROP POLICY IF EXISTS "comments_update_own" ON public.comments;
CREATE POLICY "comments_update_own" ON public.comments FOR UPDATE USING (auth.uid() = user_id);
DROP POLICY IF EXISTS "comments_delete_own" ON public.comments;
CREATE POLICY "comments_delete_own" ON public.comments FOR DELETE USING (auth.uid() = user_id);
-- realtime
-- enable realtime on posts, votes, comments
ALTER PUBLICATION supabase_realtime SET TABLE public.posts, public.votes, public.comments;
-- storage buckets
-- run these via supabase dashboard > storage or via sql:
INSERT INTO storage.buckets (id, name, public)
VALUES ('avatars', 'avatars', true)
ON CONFLICT (id) DO NOTHING;
INSERT INTO storage.buckets (id, name, public)
VALUES ('post-images', 'post-images', true)
ON CONFLICT (id) DO NOTHING;
-- storage rls policies
DROP POLICY IF EXISTS "avatar_read_all" ON storage.objects;
CREATE POLICY "avatar_read_all" ON storage.objects
    FOR SELECT USING (bucket_id = 'avatars');
DROP POLICY IF EXISTS "avatar_upload_own" ON storage.objects;
CREATE POLICY "avatar_upload_own" ON storage.objects
    FOR INSERT WITH CHECK (
        bucket_id = 'avatars' AND
        auth.uid()::text = (storage.foldername(name))[1]
    );
DROP POLICY IF EXISTS "avatar_update_own" ON storage.objects;
CREATE POLICY "avatar_update_own" ON storage.objects
    FOR UPDATE USING (
        bucket_id = 'avatars' AND
        auth.uid()::text = (storage.foldername(name))[1]
    );
DROP POLICY IF EXISTS "post_images_read_all" ON storage.objects;
CREATE POLICY "post_images_read_all" ON storage.objects
    FOR SELECT USING (bucket_id = 'post-images');

DROP POLICY IF EXISTS "post_images_upload_auth" ON storage.objects;
CREATE POLICY "post_images_upload_auth" ON storage.objects
    FOR INSERT WITH CHECK (
        bucket_id = 'post-images' AND auth.uid() IS NOT NULL
    );
-- helper view: feed
DROP VIEW IF EXISTS public.feed;
CREATE VIEW public.feed AS
SELECT
    p.id,
    p.content,
    p.image_url,
    p.created_at,
    pr.username,
    pr.avatar_url AS author_avatar,
    COALESCE(SUM(CASE WHEN v.vote_type = 1 THEN 1 ELSE 0 END), 0) AS upvote_count,
    COALESCE(SUM(CASE WHEN v.vote_type = -1 THEN 1 ELSE 0 END), 0) AS downvote_count,
    COUNT(DISTINCT c.id) AS comment_count
FROM public.posts p
JOIN public.profiles pr ON p.user_id = pr.id
LEFT JOIN public.votes v ON p.id = v.post_id
LEFT JOIN public.comments c ON p.id = c.post_id
GROUP BY p.id, pr.username, pr.avatar_url
ORDER BY p.created_at DESC;
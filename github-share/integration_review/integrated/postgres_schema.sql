BEGIN;

-- Show times in Taiwan time (UTC+8) in the Neon console and in queries. Stored values are unchanged;
-- the web app does not depend on this setting. Applies to new connections.
DO $$ BEGIN
    EXECUTE format('ALTER DATABASE %I SET timezone TO %L', current_database(), 'Asia/Taipei');
END $$;
SELECT pg_advisory_xact_lock(hashtextextended('mainsu:deletion-schema', 0));

-- Account plan is independent of remaining interview points.
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS plan_tier text NOT NULL DEFAULT 'free'
    CONSTRAINT users_plan_tier_check CHECK (plan_tier IN ('free', 'paid'));

ALTER TABLE public.users ADD COLUMN IF NOT EXISTS point_balance integer NOT NULL DEFAULT 0
    CHECK (point_balance >= 0);

-- A paid account whose points ran out chose to buy more (web_plan.py); cleared when an administrator adds points.
-- Adding points sets plan_tier='paid'; choosing not to buy more sets plan_tier='free'. Interviews are kept.
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS topup_requested_at timestamptz;

-- Administrators can open the admin console (web_admin.py).
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS is_admin boolean NOT NULL DEFAULT false;

-- Successful self-service portfolio deletions per account (web_deletions.py DELETE_LIMIT).
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS portfolio_self_delete_count integer NOT NULL DEFAULT 0
    CHECK (portfolio_self_delete_count BETWEEN 0 AND 3);

-- Starting a new interview costs 1 point (web_interviews.charge_interview): users.point_balance decreases and
-- point_transactions records delta -1 with reference_key 'interview:<session id>' and granted_by NULL.

CREATE TABLE IF NOT EXISTS public.point_transactions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    delta integer NOT NULL CHECK (delta <> 0),
    balance_after integer NOT NULL CHECK (balance_after >= 0),
    reason text NOT NULL CHECK (length(reason) > 0),
    reference_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, reference_key)
);

-- The administrator who made a manual adjustment.
ALTER TABLE public.point_transactions ADD COLUMN IF NOT EXISTS granted_by uuid
    REFERENCES public.users(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS public.web_login_sessions (
    token_hash text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    expires bigint NOT NULL
);

CREATE INDEX IF NOT EXISTS web_login_sessions_expiry_idx
    ON public.web_login_sessions (expires);

-- Bell notifications shown in the web app (web_notifications.py).
CREATE TABLE IF NOT EXISTS public.user_notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    kind text NOT NULL,             -- points / deletion_request / deletion_approved / deletion_rejected
    title text NOT NULL,
    body text,
    point_transaction_id uuid UNIQUE REFERENCES public.point_transactions(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz
);

CREATE INDEX IF NOT EXISTS user_notifications_user_created
    ON public.user_notifications (user_id, created_at DESC);

-- Portfolio deletion requests from the web app (web_deletions.py); an administrator approves or rejects.
CREATE TABLE IF NOT EXISTS public.web_portfolio_deletion_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    school_key text NOT NULL CHECK (school_key ~ '^[a-f0-9]{64}$'),
    school text NOT NULL,
    department text NOT NULL,
    reason text NOT NULL CHECK (length(btrim(reason)) > 0),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    admin_note text,
    requested_at timestamptz NOT NULL DEFAULT now(),
    handled_by uuid REFERENCES public.users(id) ON DELETE SET NULL,
    handled_at timestamptz,
    result jsonb,
    CHECK ((status = 'pending') = (handled_at IS NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS web_portfolio_deletion_one_pending
    ON public.web_portfolio_deletion_requests (user_id, school_key) WHERE status = 'pending';

-- Legacy counts only tracked administrator approvals.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'web_portfolio_deletion_requests'
            AND column_name = 'self_service') THEN
        ALTER TABLE public.web_portfolio_deletion_requests ADD COLUMN self_service boolean NOT NULL DEFAULT false;
        UPDATE public.users SET portfolio_self_delete_count = 0 WHERE portfolio_self_delete_count <> 0;
    END IF;
END $$;
ALTER TABLE public.web_portfolio_deletion_requests ADD COLUMN IF NOT EXISTS submission_at text;

-- Site text that administrators edit in the web app (web_content.py).
-- key 'user_guide': {"sections":[{id,title,summary,body,audience}], "faqs":[{q,a,audience}]}.
-- key 'plans': {"title","subtitle","description","packages":[{name,points,bonus,price,note}],"features":[text]}.
-- No row means the web app shows its built-in default guide.
CREATE TABLE IF NOT EXISTS public.site_content (
    key text PRIMARY KEY,
    content jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid REFERENCES public.users(id) ON DELETE SET NULL
);


-- One row per question bank practice started (web_interviews.py). Rows stay when a practice is given up,
-- so the free plan's 3 practices a day count abandoned ones too.
CREATE TABLE IF NOT EXISTS public.practice_starts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    session_key text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS practice_starts_user_day ON public.practice_starts (user_id, started_at);

COMMIT;

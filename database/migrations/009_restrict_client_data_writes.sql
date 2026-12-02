-- ==============================================================================
-- PIXEL-T — Database Migration: 009_restrict_client_data_writes.sql
-- Description: Restrict direct client analysis writes, close SEC-006 (doctor
--              profile deletion), and protect administrator-managed fields.
-- ==============================================================================

-- 1. TRIGGER PENJAGA KOLOM TERLINDUNGI DOCTOR_PROFILES
-- Doctor profiles remain editable by their owners, but clients may only create
-- ordinary pending doctor profiles. On upsert/update, keep backend-managed
-- approval and verification fields unchanged instead of rejecting profile saves.
CREATE OR REPLACE FUNCTION public.prevent_client_doctor_protected_field_changes()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $$
BEGIN
    -- Bypass trigger for trusted server-side execution contexts:
    -- 1. Non-client roles (service_role, postgres, supabase_auth_admin, migration runner, SQL Editor, trigger 008)
    -- 2. Authenticated administrators (verified via server-managed app_metadata->>'role' = 'admin')
    IF current_user NOT IN ('authenticated', 'anon')
       OR COALESCE(auth.jwt()->'app_metadata'->>'role', '') = 'admin'
    THEN
        RETURN NEW;
    END IF;

    -- For client callers (authenticated / anon):
    -- Do NOT raise exceptions to avoid breaking upsert operations from the frontend (ON CONFLICT DO UPDATE).
    IF TG_OP = 'INSERT' THEN
        -- Normalize client inserts to standard pending doctor state
        NEW.role := 'doctor';
        NEW.account_status := 'pending';
        NEW.is_verified := false;
        NEW.approved_by := NULL;
        NEW.approved_at := NULL;
        NEW.rejection_reason := NULL;
    ELSIF TG_OP = 'UPDATE' THEN
        -- Revert all protected/administrative fields to their existing values
        NEW.role := OLD.role;
        NEW.account_status := OLD.account_status;
        NEW.user_id := OLD.user_id;
        NEW.approved_by := OLD.approved_by;
        NEW.approved_at := OLD.approved_at;
        NEW.rejection_reason := OLD.rejection_reason;
        NEW.is_verified := OLD.is_verified;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS prevent_client_doctor_protected_field_changes
    ON public.doctor_profiles;
CREATE TRIGGER prevent_client_doctor_protected_field_changes
    BEFORE INSERT OR UPDATE ON public.doctor_profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.prevent_client_doctor_protected_field_changes();

-- 2. TUTUP SEC-006: CABUT POLICY DELETE PADA DOCTOR_PROFILES
-- Drop broad client DELETE policy on doctor_profiles (created in 004:78-82).
-- Clinicians must not be able to delete their own profile row. Account deletion
-- is exclusively handled at auth level, which cascades safely at system level.
DROP POLICY IF EXISTS "Users can delete own doctor profile" ON public.doctor_profiles;

-- Remove non-RLS-sensitive privileges from browser roles while preserving
-- the profile CRUD operations allowed by the existing owner policies.
-- Note: service_role is intentionally NOT revoked.
REVOKE ALL PRIVILEGES ON TABLE public.doctor_profiles
    FROM PUBLIC, anon, authenticated;

DO $$
BEGIN
    IF current_setting('server_version_num')::integer >= 170000 THEN
        EXECUTE 'REVOKE MAINTAIN ON TABLE public.doctor_profiles FROM PUBLIC, anon, authenticated';
    END IF;
END;
$$;

DO $$
DECLARE
    column_record RECORD;
BEGIN
    FOR column_record IN
        SELECT attname
        FROM pg_catalog.pg_attribute
        WHERE attrelid = 'public.doctor_profiles'::regclass
          AND attnum > 0
          AND NOT attisdropped
    LOOP
        EXECUTE format(
            'REVOKE SELECT (%1$I), INSERT (%1$I), UPDATE (%1$I), REFERENCES (%1$I) ON TABLE public.doctor_profiles FROM PUBLIC, anon, authenticated',
            column_record.attname
        );
    END LOOP;
END;
$$;

-- Authenticated users retain SELECT, INSERT, UPDATE on doctor_profiles.
-- Explicitly exclude DELETE from authenticated to enforce defense-in-depth for SEC-006.
REVOKE DELETE ON TABLE public.doctor_profiles FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON TABLE public.doctor_profiles
    TO authenticated;

-- 3. PEMBATASAN HAK TULIS KLIEN PADA ANALYSES & STORAGE
-- Reset direct table grants so browser roles cannot retain non-DML privileges
-- such as TRUNCATE, REFERENCES, and TRIGGER. Regrant only the access required
-- by each application role.
-- Policies created in 001:84-103:
DROP POLICY IF EXISTS "Users can insert own analyses" ON public.analyses;
DROP POLICY IF EXISTS "Users can update own analyses" ON public.analyses;
DROP POLICY IF EXISTS "Users can delete own analyses" ON public.analyses;

-- Analysis assets upload & delete policies created in 001:123-153 are dropped.
-- The read policy "Users can read own analysis assets" (001:134) is KEPT intact.
DROP POLICY IF EXISTS "Users can upload own analysis assets" ON storage.objects;
DROP POLICY IF EXISTS "Users can delete own analysis assets" ON storage.objects;

-- Note: service_role is intentionally NOT revoked.
REVOKE ALL PRIVILEGES ON TABLE public.analyses
    FROM PUBLIC, anon, authenticated;

-- MAINTAIN was added in PostgreSQL 17. Keep older server versions parse-safe,
-- while removing it explicitly where the privilege is supported.
DO $$
BEGIN
    IF current_setting('server_version_num')::integer >= 170000 THEN
        EXECUTE 'REVOKE MAINTAIN ON TABLE public.analyses FROM PUBLIC, anon, authenticated';
    END IF;
END;
$$;

-- Table-level REVOKE does not remove independent column-level grants. Clear
-- all column grants for the roles whose table privileges are reset below.
DO $$
DECLARE
    column_record RECORD;
BEGIN
    FOR column_record IN
        SELECT attname
        FROM pg_catalog.pg_attribute
        WHERE attrelid = 'public.analyses'::regclass
          AND attnum > 0
          AND NOT attisdropped
    LOOP
        EXECUTE format(
            'REVOKE SELECT (%1$I), INSERT (%1$I), UPDATE (%1$I), REFERENCES (%1$I) ON TABLE public.analyses FROM PUBLIC, anon, authenticated',
            column_record.attname
        );
    END LOOP;
END;
$$;

-- Authenticated users retain owner-scoped reads through the existing SELECT
-- policy "Users can view own analyses" (001:77-81). Analysis writes remain
-- exclusively on the backend service-role path.
GRANT SELECT ON TABLE public.analyses TO authenticated;

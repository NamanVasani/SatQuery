-- SatQuery: switch on Row Level Security (RLS) for every table in the public schema.
--
-- Why: Supabase also publishes the public schema through its Data API (PostgREST) to
-- anyone holding the project's anon key. SatQuery itself never uses that API: the
-- server connects directly as the "postgres" owner role, which is NOT limited by RLS.
-- With RLS on and no policies, the Data API returns nothing, while SatQuery works as before.
--
-- Safe to run more than once. Run it in the Supabase SQL editor (or psql "$DATABASE_URL"
-- -f deploy/supabase/enable_rls.sql) AFTER the app has started once, so all tables exist.
-- Do not add FORCE ROW LEVEL SECURITY: that would also block the app's own owner role.

DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t.tablename);
  END LOOP;
END $$;

-- Check: every row should say rowsecurity = true.
SELECT tablename, rowsecurity FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;

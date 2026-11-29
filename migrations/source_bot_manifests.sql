CREATE TABLE public.source_bot_attempts (
 run_id text PRIMARY KEY,
 cycle_id text NOT NULL REFERENCES public.source_bot_cycles(cycle_id),
 started_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX source_bot_attempts_cycle ON public.source_bot_attempts(cycle_id);
CREATE TABLE public.source_bot_manifests (
 cycle_id text PRIMARY KEY REFERENCES public.source_bot_cycles(cycle_id),
 manifest jsonb NOT NULL,
 manifest_hash text NOT NULL CHECK (manifest_hash ~ '^[0-9a-f]{64}$'),
 frozen_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE public.source_bot_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.source_bot_manifests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.source_bot_attempts, public.source_bot_manifests FROM anon, authenticated;
CREATE FUNCTION public.guard_source_bot_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP <> 'INSERT' THEN
  RAISE EXCEPTION 'Bronwaarnemingen en manifesten zijn append-only';
 END IF;
 IF TG_TABLE_NAME='source_bot_items' AND
    (SELECT status FROM public.source_bot_cycles WHERE cycle_id=NEW.cycle_id) IS DISTINCT FROM 'running' THEN
  RAISE EXCEPTION 'Nieuwe waarnemingen vereisen een actieve broncyclus';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER source_bot_items_frozen BEFORE INSERT OR UPDATE OR DELETE ON public.source_bot_items
 FOR EACH ROW EXECUTE FUNCTION public.guard_source_bot_snapshot();
CREATE TRIGGER source_bot_manifest_frozen BEFORE UPDATE OR DELETE ON public.source_bot_manifests
 FOR EACH ROW EXECUTE FUNCTION public.guard_source_bot_snapshot();
CREATE TRIGGER source_bot_attempt_frozen BEFORE UPDATE OR DELETE ON public.source_bot_attempts
 FOR EACH ROW EXECUTE FUNCTION public.guard_source_bot_snapshot();
-- Only the original and latest recorded runs are known for pre-migration cycles.
-- Never infer arbitrary older GitHub failures as belonging to a cycle.
INSERT INTO public.source_bot_attempts(run_id,cycle_id)
 SELECT origin_run_id,cycle_id FROM public.source_bot_cycles
 UNION SELECT last_run_id,cycle_id FROM public.source_bot_cycles WHERE true
 ON CONFLICT DO NOTHING;

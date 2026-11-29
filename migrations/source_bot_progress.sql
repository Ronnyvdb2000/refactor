CREATE TABLE public.source_bot_cycles (
 cycle_id text PRIMARY KEY,
 bot text NOT NULL CHECK (bot IN ('hoogl','beurssign')),
 status text NOT NULL CHECK (status IN ('running','paused','publishing','completed','needs_review')),
 origin_run_id text NOT NULL,
 source_sha text NOT NULL,
 universe jsonb NOT NULL,
 config_hash text NOT NULL,
 processed integer NOT NULL DEFAULT 0,
 total integer NOT NULL,
 next_allowed_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 last_run_id text NOT NULL,
 detail text NOT NULL DEFAULT ''
);
CREATE TABLE public.source_bot_items (
 cycle_id text NOT NULL REFERENCES public.source_bot_cycles(cycle_id),
 item_key text NOT NULL,
 payload jsonb,
 observed_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(cycle_id,item_key)
);
ALTER TABLE public.source_bot_cycles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.source_bot_items ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.source_bot_cycles, public.source_bot_items FROM anon, authenticated;
CREATE TABLE public.source_bot_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 cycle_id text NOT NULL REFERENCES public.source_bot_cycles(cycle_id),
 recorded_at timestamptz NOT NULL DEFAULT now(),
 actor text NOT NULL DEFAULT current_user,
 old_status text,
 new_status text NOT NULL,
 next_allowed_at timestamptz NOT NULL,
 detail text NOT NULL
);
ALTER TABLE public.source_bot_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.source_bot_events FROM anon, authenticated;
CREATE FUNCTION public.record_source_bot_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' OR OLD.status IS DISTINCT FROM NEW.status OR OLD.next_allowed_at IS DISTINCT FROM NEW.next_allowed_at OR OLD.detail IS DISTINCT FROM NEW.detail THEN
  INSERT INTO public.source_bot_events(cycle_id,old_status,new_status,next_allowed_at,detail)
  VALUES(NEW.cycle_id,CASE WHEN TG_OP='UPDATE' THEN OLD.status ELSE NULL END,NEW.status,NEW.next_allowed_at,NEW.detail);
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER source_bot_event AFTER INSERT OR UPDATE ON public.source_bot_cycles
 FOR EACH ROW EXECUTE FUNCTION public.record_source_bot_event();

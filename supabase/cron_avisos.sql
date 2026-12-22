-- Avisos del asistente cada 10 minutos, desde la base de Vocalis (opcional).
-- El cron de Vercel ya manda dos llamadas por día (07:30 y ~10:00). Con esto, además,
-- el aviso previo a cada turno (40 min antes) y los recordatorios salen a horario.
-- Se pega una sola vez en Supabase > SQL Editor del proyecto de Vocalis.
-- Para sacarlo: select cron.unschedule('vocalis-previa'); select cron.unschedule('vocalis-repaso');
create extension if not exists pg_cron;
create extension if not exists pg_net;

-- 07:00 a 21:50 de Argentina (UTC-3) = 10:00 a 00:50 UTC
select cron.schedule('vocalis-previa', '*/10 10-23,0 * * *',
  $$ select net.http_post(url := 'https://vocalislab.onrender.com/api/asistente/previa',
                          timeout_milliseconds := 60000) $$);

-- 07:30, 07:40 y 07:50 de Argentina: si el servidor estaba dormido, el segundo llega.
select cron.schedule('vocalis-repaso', '30,40,50 10 * * *',
  $$ select net.http_post(url := 'https://vocalislab.onrender.com/api/asistente/repaso-dia',
                          timeout_milliseconds := 60000) $$);

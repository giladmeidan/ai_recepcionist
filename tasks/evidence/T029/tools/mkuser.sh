#!/bin/bash
# usage: mkuser.sh <email> <password>   (test user via SQL, as the brief allows)
EMAIL="$1"; PW="$2"
docker exec -i supabase_db_ai_recepcionist psql -U postgres -v ON_ERROR_STOP=1 -q <<SQL
with u as (
  insert into auth.users (instance_id,id,aud,role,email,encrypted_password,email_confirmed_at,
    confirmation_token,recovery_token,email_change_token_new,email_change,email_change_token_current,
    reauthentication_token,phone_change,phone_change_token,
    raw_app_meta_data,raw_user_meta_data,created_at,updated_at)
  values ('00000000-0000-0000-0000-000000000000',gen_random_uuid(),'authenticated','authenticated','$EMAIL',
    extensions.crypt('$PW', extensions.gen_salt('bf')),now(),'','','','','','','','',
    '{"provider":"email","providers":["email"]}','{}',now(),now())
  returning id,email)
insert into auth.identities (provider_id,user_id,identity_data,provider,created_at,updated_at,last_sign_in_at)
select id::text,id,jsonb_build_object('sub',id::text,'email',email,'email_verified',true),'email',now(),now(),now() from u;
SQL

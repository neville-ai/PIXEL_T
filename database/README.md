# PIXEL-T Database

PIXEL-T uses Supabase PostgreSQL for application metadata and Supabase Storage for image and profile objects. The detailed field-level model is in [DataModelSpecification.md](../docs/DataModelSpecification.md).

## Migrations

Apply the SQL files in `migrations/` in filename order using the project's controlled Supabase migration process. This repository does not configure an automatic migration runner. Review and back up the target database before applying schema changes.

| Migration | Purpose |
|---|---|
| `001_create_analyses_and_storage.sql` | Create the analyses table, `analysis-assets` bucket, and row/object access policies |
| `002_add_ai_pipeline_metadata.sql` | Add AI pipeline metadata to analyses |
| `003_add_analysis_progress.sql` | Add analysis progress fields |
| `004_create_doctor_profiles.sql` | Create doctor profiles and row-level security policies |
| `005_create_profile_avatars_bucket.sql` | Create the `profile-avatars` bucket and access policies |
| `006_add_avatar_url_to_doctor_profiles.sql` | Add the avatar URL field |
| `007_add_role_and_account_status.sql` | Add doctor role and account-status fields and server policies |
| `008_create_doctor_profile_trigger.sql` | Create the doctor-profile signup trigger |
| `009_restrict_client_data_writes.sql` | Restrict analyses to backend writes; remove direct analysis-object policies; enforce avatar upload limits and least-privilege table/column ACLs |

Migration 009 is a local proposal and has not been applied to the live Supabase
project. It requires a separate read-only preflight and explicit approval
before application.

The application tables are `analyses` and `doctor_profiles`. Supabase Auth owns the authentication identities; PIXEL-T does not create a separate public `users` table. Row-level security is enabled by the migrations.

## Storage and seed data

- `analysis-assets` stores uploaded images and generated analysis artifacts; the database stores metadata and object paths.
- `profile-avatars` stores profile images.
- No seed SQL files are currently tracked under `seed/`.

The backend uses server-side Supabase credentials for its database and storage operations. The frontend uses only the Supabase URL and anon key; never expose the service-role key to the browser.

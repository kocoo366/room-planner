# Worker (Colab free T4)

Polls Supabase `jobs` (status=pending, every 3s), runs pipelines, uploads results.
Setup and restart steps are filled in at T04 / T13.

Secrets (Colab Secrets only, never in git): `SUPABASE_SERVICE_KEY`, `HF_TOKEN`.

If Colab disconnects: jobs stay `pending` → reopen worker.ipynb → Runtime ▸ Run all.

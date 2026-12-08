PROJECT := $(shell gcloud config get-value project)
REGION  := europe-north1
BUCKET  := tokenledger-$(PROJECT)
SHARED  := ../../schema.sql ../../host_tokens.json ../../core/python/ledger.py

deploy:
	cp $(SHARED) .
	gcloud functions deploy tokenledger-ingest --gen2 --runtime python313 --region $(REGION) \
	  --source . --entry-point handler --trigger-http --allow-unauthenticated \
	  --max-instances 1 --concurrency 1 --memory 256Mi --timeout 30s \
	  --set-env-vars BUCKET=$(BUCKET),DB_KEY=usage.db

bucket:   # one-time setup
	gcloud storage buckets create gs://$(BUCKET) --location $(REGION) --uniform-bucket-level-access
	gcloud storage buckets add-iam-policy-binding gs://$(BUCKET) \
	  --member allUsers --role roles/storage.objectViewer
	gcloud storage buckets update gs://$(BUCKET) --cors-file cors.json

.PHONY: deploy bucket

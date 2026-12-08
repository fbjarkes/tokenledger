SHARED := ../../schema.sql ../../host_tokens.json ../../core/python/ledger.py

build:
	cp $(SHARED) ingest/
	sam build

deploy: build
	sam deploy

.PHONY: build deploy

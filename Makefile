.PHONY: build run redis test quality cache load local image summary rules

local: build
	bash tests/local.sh

build:
	go build -trimpath -o .local/pulse ./cmd/pulse

image:
	CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o .local/image/pulse ./cmd/pulse
	docker build -f Dockerfile.local -t pulsemetrics:local .local/image

run:
	go run ./cmd/pulse

redis:
	redis-server --bind 127.0.0.1 --port 6379 --save '' --appendonly no --maxmemory 96mb --maxmemory-policy volatile-lru

test:
	go vet ./...
	REQUIRE_REDIS=1 go test -count=1 -race -v ./...

URL ?= http://127.0.0.1:8080
quality:
	python3 tests/check.py quality $(URL)

cache:
	python3 tests/check.py cache $(URL)

load:
	bash tests/load.sh $(URL)

summary:
	python3 tests/summary.py $(OUT)

rules:
	docker run --rm --entrypoint /bin/promtool -v "$(CURDIR)/monitoring:/rules:ro" \
		-w /rules prom/prometheus:v3.10.0 test rules rules.test.yml
